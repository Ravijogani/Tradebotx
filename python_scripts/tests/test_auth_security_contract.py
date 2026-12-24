"""Regression checks for login OTP gating and signup email confirmation."""
import pathlib

REPO = pathlib.Path(__file__).resolve().parents[2]
LOGIN = (REPO / "src/pages/auth/Login.tsx").read_text(encoding="utf-8")
OTP_UI = (REPO / "src/components/auth/OTPVerification.tsx").read_text(encoding="utf-8")
OTP_MIGRATION = (REPO / "supabase/migrations/20261225110000_lock_down_otp_verification.sql").read_text(encoding="utf-8")


def test_login_clears_temporary_session_before_sending_otp():
    signout = LOGIN.index("supabase.auth.signOut({ scope: 'local' })")
    session_check = LOGIN.index("supabase.auth.getSession()", signout)
    send_otp = LOGIN.index("supabase.functions.invoke('send-otp'", signout)
    assert signout < session_check < send_otp
    assert "if (sessionCheckError || sessionCheck.session)" in LOGIN


def test_failed_otp_delivery_cannot_leave_password_session_active():
    send_otp = LOGIN.index("supabase.functions.invoke('send-otp'")
    failure = LOGIN.index("throw new Error('Failed to send verification code", send_otp)
    assert "supabase.auth.signOut({ scope: 'local' })" in LOGIN[:send_otp]
    assert failure > send_otp


def test_signup_otp_is_the_supabase_email_confirmation_event():
    assert "IF p_otp_type = 'signup' THEN" in OTP_MIGRATION
    assert "UPDATE auth.users" in OTP_MIGRATION
    assert "email_confirmed_at = COALESCE(email_confirmed_at, now())" in OTP_MIGRATION


def test_otp_verification_is_server_side_and_single_use():
    assert "supabase.functions.invoke('verify-otp'" in OTP_UI
    assert "SET verified = true" in OTP_MIGRATION
    assert "attempts < 5" in OTP_MIGRATION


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
