"""The Windows calls setup.py makes through ctypes: Authenticode signatures of the installers it downloads
and elevated runs of the ones that ask for administrator rights. These used to go through Windows
PowerShell, which fails to load its own modules when started from PowerShell 7, whose PSModulePath it
inherits (huntdown-vita issue #14): Get-AuthenticodeSignature and Start-Process were missing."""

import ctypes
import ctypes.wintypes as wt

kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
kernel32.CloseHandle.argtypes = [wt.HANDLE]


def check(ok, what):
    """ok, or an OSError with Windows' last error when it is 0 or None."""
    if not ok:
        raise OSError(ctypes.get_last_error(), f'{what} failed')
    return ok


# ---------------------------------------------------------------- Authenticode

wintrust = ctypes.WinDLL('wintrust', use_last_error=True)
crypt32 = ctypes.WinDLL('crypt32', use_last_error=True)


class Guid(ctypes.Structure):
    _fields_ = [('Data1', wt.DWORD), ('Data2', wt.WORD), ('Data3', wt.WORD), ('Data4', wt.BYTE * 8)]


# WINTRUST_ACTION_GENERIC_VERIFY_V2, Authenticode's policy
GENERIC_VERIFY_V2 = Guid(0x00AAC56B, 0xCD44, 0x11D0, (wt.BYTE * 8)(0x8C, 0xC2, 0x00, 0xC0, 0x4F, 0xC2, 0x95, 0xEE))


class WintrustFileInfo(ctypes.Structure):  # WINTRUST_FILE_INFO
    _fields_ = [
        ('cbStruct', wt.DWORD),
        ('pcwszFilePath', wt.LPCWSTR),
        ('hFile', wt.HANDLE),
        ('pgKnownSubject', ctypes.c_void_p),
    ]


class WintrustData(ctypes.Structure):  # WINTRUST_DATA, its union as the file pointer
    _fields_ = [
        ('cbStruct', wt.DWORD),
        ('pPolicyCallbackData', ctypes.c_void_p),
        ('pSIPClientData', ctypes.c_void_p),
        ('dwUIChoice', wt.DWORD),
        ('fdwRevocationChecks', wt.DWORD),
        ('dwUnionChoice', wt.DWORD),
        ('pFile', ctypes.POINTER(WintrustFileInfo)),
        ('dwStateAction', wt.DWORD),
        ('hWVTStateData', wt.HANDLE),
        ('pwszURLReference', wt.LPWSTR),
        ('dwProvFlags', wt.DWORD),
        ('dwUIContext', wt.DWORD),
        ('pSignatureSettings', ctypes.c_void_p),
    ]


class CryptProviderCert(ctypes.Structure):  # CRYPT_PROVIDER_CERT, its first two fields
    _fields_ = [('cbStruct', wt.DWORD), ('pCert', ctypes.c_void_p)]


WTD_UI_NONE = 2
WTD_REVOKE_NONE = 0
WTD_CHOICE_FILE = 1
WTD_STATEACTION_VERIFY = 1
WTD_STATEACTION_CLOSE = 2
WTD_REVOCATION_CHECK_NONE = 0x10
CERT_NAME_RDN_TYPE = 2
CERT_X500_NAME_STR = 3
CERT_NAME_STR_REVERSE_FLAG = 0x02000000
# WinVerifyTrust's results, named as Get-AuthenticodeSignature's SignatureStatus names them
TRUST_STATUS = {
    0: 'Valid',
    0x800B0100: 'NotSigned',  # TRUST_E_NOSIGNATURE
    0x800B0003: 'NotSupportedFileFormat',  # TRUST_E_SUBJECT_FORM_UNKNOWN
    0x80096010: 'HashMismatch',  # TRUST_E_BAD_DIGEST
    0x800B0109: 'NotTrusted',  # CERT_E_UNTRUSTEDROOT
    0x800B010A: 'NotTrusted',  # CERT_E_CHAINING
    0x800B0111: 'NotTrusted',  # TRUST_E_EXPLICIT_DISTRUST
    0x800B0101: 'NotTrusted',  # CERT_E_EXPIRED
}

wintrust.WinVerifyTrust.restype = wt.LONG
wintrust.WinVerifyTrust.argtypes = [wt.HWND, ctypes.POINTER(Guid), ctypes.c_void_p]
wintrust.WTHelperProvDataFromStateData.restype = ctypes.c_void_p
wintrust.WTHelperProvDataFromStateData.argtypes = [wt.HANDLE]
wintrust.WTHelperGetProvSignerFromChain.restype = ctypes.c_void_p
wintrust.WTHelperGetProvSignerFromChain.argtypes = [ctypes.c_void_p, wt.DWORD, wt.BOOL, wt.DWORD]
wintrust.WTHelperGetProvCertFromChain.restype = ctypes.POINTER(CryptProviderCert)
wintrust.WTHelperGetProvCertFromChain.argtypes = [ctypes.c_void_p, wt.DWORD]
crypt32.CertGetNameStringW.restype = wt.DWORD
crypt32.CertGetNameStringW.argtypes = [ctypes.c_void_p, wt.DWORD, wt.DWORD, ctypes.c_void_p, wt.LPWSTR, wt.DWORD]


def authenticode(path):
    """(status, signer subject) of a file's embedded Authenticode signature, as Get-AuthenticodeSignature
    gives them: status 'Valid', 'NotSigned', 'HashMismatch', 'NotTrusted', ..., and the signing certificate's
    subject 'CN=..., O=..., C=...' or '' when there is none. Revocation is not checked: setup pins every
    download's hash."""
    info = WintrustFileInfo(cbStruct=ctypes.sizeof(WintrustFileInfo), pcwszFilePath=str(path))
    data = WintrustData(
        cbStruct=ctypes.sizeof(WintrustData),
        dwUIChoice=WTD_UI_NONE,
        fdwRevocationChecks=WTD_REVOKE_NONE,
        dwUnionChoice=WTD_CHOICE_FILE,
        pFile=ctypes.pointer(info),
        dwStateAction=WTD_STATEACTION_VERIFY,
        dwProvFlags=WTD_REVOCATION_CHECK_NONE,
    )
    action = Guid.from_buffer_copy(GENERIC_VERIFY_V2)
    try:
        result = wintrust.WinVerifyTrust(None, ctypes.byref(action), ctypes.byref(data)) & 0xFFFFFFFF
        return TRUST_STATUS.get(result, f'error 0x{result:08X}'), signer_subject(data.hWVTStateData)
    finally:
        data.dwStateAction = WTD_STATEACTION_CLOSE
        wintrust.WinVerifyTrust(None, ctypes.byref(action), ctypes.byref(data))


def signer_subject(state):
    """The subject of the signing certificate WinVerifyTrust found, or ''."""
    provider = wintrust.WTHelperProvDataFromStateData(state) if state else None
    signer = wintrust.WTHelperGetProvSignerFromChain(provider, 0, False, 0) if provider else None
    cert = wintrust.WTHelperGetProvCertFromChain(signer, 0) if signer else None
    if not cert or not cert.contents.pCert:
        return ''
    kind = wt.DWORD(CERT_X500_NAME_STR | CERT_NAME_STR_REVERSE_FLAG)
    size = crypt32.CertGetNameStringW(cert.contents.pCert, CERT_NAME_RDN_TYPE, 0, ctypes.byref(kind), None, 0)
    buffer = ctypes.create_unicode_buffer(size)
    crypt32.CertGetNameStringW(cert.contents.pCert, CERT_NAME_RDN_TYPE, 0, ctypes.byref(kind), buffer, size)
    return buffer.value


# ---------------------------------------------------------------- elevated runs

shell32 = ctypes.WinDLL('shell32', use_last_error=True)


class ShellExecuteInfo(ctypes.Structure):  # SHELLEXECUTEINFOW
    _fields_ = [
        ('cbSize', wt.DWORD),
        ('fMask', wt.ULONG),
        ('hwnd', wt.HWND),
        ('lpVerb', wt.LPCWSTR),
        ('lpFile', wt.LPCWSTR),
        ('lpParameters', wt.LPCWSTR),
        ('lpDirectory', wt.LPCWSTR),
        ('nShow', ctypes.c_int),
        ('hInstApp', wt.HINSTANCE),
        ('lpIDList', ctypes.c_void_p),
        ('lpClass', wt.LPCWSTR),
        ('hkeyClass', wt.HKEY),
        ('dwHotKey', wt.DWORD),
        ('hIconOrMonitor', wt.HANDLE),
        ('hProcess', wt.HANDLE),
    ]


SEE_MASK_NOCLOSEPROCESS = 0x40
SEE_MASK_NOASYNC = 0x100
# No error dialogs (a missing program): ShellExecuteEx fails with the error instead, and ERROR_CANCELLED
# then only means a refused UAC prompt, which this flag does not hide.
SEE_MASK_FLAG_NO_UI = 0x400
SW_SHOWNORMAL = 1
INFINITE = 0xFFFFFFFF
ERROR_CANCELLED = 1223  # the user said no to UAC

shell32.ShellExecuteExW.restype = wt.BOOL
shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(ShellExecuteInfo)]
kernel32.WaitForSingleObject.restype = wt.DWORD
kernel32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
kernel32.GetExitCodeProcess.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]


def run_elevated(program, arguments, verb='runas'):
    """Run a program with administrator rights (UAC asks), wait for it and return its exit code. Raises an
    OSError with errno ERROR_CANCELLED when the user refuses. verb 'open' runs it without elevation, for
    testing."""
    info = ShellExecuteInfo(
        cbSize=ctypes.sizeof(ShellExecuteInfo),
        fMask=SEE_MASK_NOCLOSEPROCESS | SEE_MASK_NOASYNC | SEE_MASK_FLAG_NO_UI,
        lpVerb=verb,
        lpFile=str(program),
        lpParameters=arguments,
        nShow=SW_SHOWNORMAL,
    )
    check(shell32.ShellExecuteExW(ctypes.byref(info)), f'Running {program} as administrator')
    if not info.hProcess:
        return 0
    try:
        kernel32.WaitForSingleObject(info.hProcess, INFINITE)
        code = wt.DWORD()
        check(kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(code)), 'GetExitCodeProcess')
        return code.value
    finally:
        kernel32.CloseHandle(info.hProcess)
