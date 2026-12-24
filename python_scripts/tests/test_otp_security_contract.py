"""Static contract checks for public OTP delivery abuse controls."""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
SOURCE = (ROOT.parent / "supabase/functions/send-otp/index.ts").read_text(encoding="utf-8")


def test_otp_request_validates_email_and_purpose():
    assert "A valid email address is required" in SOURCE
    assert "Unsupported OTP purpose" in SOURCE
    assert "allowedOtpTypes" in SOURCE


def test_rate_limit_failures_do_not_fail_open():
    assert "if (error || !Array.isArray(data)" in SOURCE
    assert "OTP verification service is temporarily unavailable" in SOURCE
    assert "Too many verification requests" in SOURCE


def test_database_generates_the_otp_instead_of_accepting_client_code():
    assert "const { email: rawEmail, otp_type, otpType = 'signup' }" in SOURCE
    assert "p_otp_type: finalOtpType" in SOURCE
    assert "const otpCode = otpData[0].otp_code" in SOURCE
    assert "const { email, otp_code" not in SOURCE


def test_admin_otp_uses_supported_login_email_template():
    assert "finalOtpType === 'admin_login' ? 'login' : finalOtpType" in SOURCE


def main():
    tests = [value for name, value in globals().items()
             if name.startswith("test_") and callable(value)]
    failures = []
    for test in tests:
        try:
            test()
            print(f"PASS: {test.__name__}")
        except Exception as exc:
            failures.append((test.__name__, exc))
            print(f"FAIL: {test.__name__}: {type(exc).__name__}: {exc}")
    print(f"\n{len(tests) - len(failures)} passed, {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
