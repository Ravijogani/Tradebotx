"""Static security checks for the OTP delivery and verification lifecycle."""
import pathlib

REPO = pathlib.Path(__file__).resolve().parents[2]
LOGIN = (REPO / "src/pages/auth/Login.tsx").read_text(encoding="utf-8")
SIGNUP = (REPO / "src/components/auth/SignupDialog.tsx").read_text(encoding="utf-8")
SEND = (REPO / "supabase/functions/send-otp/index.ts").read_text(encoding="utf-8")
VERIFY = (REPO / "supabase/functions/verify-otp/index.ts").read_text(encoding="utf-8")
MIGRATION = (REPO / "supabase/migrations/20261225110001_lock_down_otp_verification.sql").read_text(encoding="utf-8")
OTP_UI = (REPO / "src/components/auth/OTPVerification.tsx").read_text(encoding="utf-8")
CONFIG = (REPO / "supabase/config.toml").read_text(encoding="utf-8")


def test_otp_requests_validate_email_and_purpose():
    assert "A valid email address is required" in SEND
    assert "Unsupported OTP purpose" in SEND
    assert "allowedOtpTypes" in SEND


def test_rate_limit_service_fails_closed():
    assert "OTP rate limiter unavailable or returned invalid data" in SEND
    assert "OTP verification service is temporarily unavailable" in SEND
    assert "Too many verification requests" in SEND


def test_only_database_generated_codes_are_sent():
    assert "generate_otp" in SEND
    assert "const otpCode = otpData[0].otp_code" in SEND
    assert "otp_code" not in SEND.split("const { email: rawEmail", 1)[1].split("const finalOtpType", 1)[0]


def test_otp_storage_and_generation_are_not_public():
    assert 'DROP POLICY IF EXISTS "Anyone can insert OTPs"' in MIGRATION
    assert "REVOKE ALL ON TABLE public.user_otps FROM PUBLIC, anon, authenticated" in MIGRATION
    assert "REVOKE ALL ON FUNCTION public.generate_otp(text, uuid, text) FROM PUBLIC, anon, authenticated" in MIGRATION
    assert "GRANT EXECUTE ON FUNCTION public.generate_otp(text, uuid, text) TO service_role" in MIGRATION


def test_verification_is_service_only_and_attempts_are_capped():
    assert "verify_otp_secure" in MIGRATION
    assert "REVOKE ALL ON FUNCTION public.verify_otp_secure(text, text, text) FROM PUBLIC, anon, authenticated" in MIGRATION
    assert "GRANT EXECUTE ON FUNCTION public.verify_otp_secure(text, text, text) TO service_role" in MIGRATION
    assert "attempts < 5" in MIGRATION
    assert "SET attempts = attempts + 1" in MIGRATION
    assert "SET verified = true" in MIGRATION


def test_browser_uses_server_verification_endpoint():
    assert "supabase.functions.invoke('verify-otp'" in OTP_UI
    assert "verify_otp_secure" in VERIFY
    assert "SUPABASE_SERVICE_ROLE_KEY" in VERIFY
    assert "slice(0, 6)" in OTP_UI


def test_signup_can_verify_before_an_authenticated_session_exists():
    section = CONFIG.split("[functions.verify-otp]", 1)[1].split("[", 1)[0]
    assert "verify_jwt = false" in section


def test_signup_otp_confirms_the_supabase_auth_user():
    assert "IF p_otp_type = 'signup' THEN" in MIGRATION
    assert "UPDATE auth.users" in MIGRATION
    assert "email_confirmed_at = COALESCE(email_confirmed_at, now())" in MIGRATION


def test_admin_otp_generation_is_restricted_to_admin_users():
    assert "IF p_otp_type = 'admin_login' THEN" in MIGRATION
    assert "public.has_role(v_target_user_id, 'admin')" in MIGRATION



def test_login_clears_temporary_session_before_sending_otp():
    signout = LOGIN.index("supabase.auth.signOut({ scope: 'local' })")
    session_check = LOGIN.index("supabase.auth.getSession()", signout)
    send_otp = LOGIN.index("supabase.functions.invoke('send-otp'", signout)
    assert signout < session_check < send_otp
    assert "if (sessionCheckError || sessionCheck.session)" in LOGIN


def test_signup_clears_any_auth_session_before_email_otp():
    signup = SIGNUP.index("supabase.auth.signUp")
    signout = SIGNUP.index("supabase.auth.signOut({ scope: 'local' })", signup)
    session_check = SIGNUP.index("supabase.auth.getSession()", signout)
    send_otp = SIGNUP.index("supabase.functions.invoke('send-otp'", signout)
    assert signup < signout < session_check < send_otp
    assert "if (signupSessionError || signupSessionCheck.session)" in SIGNUP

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
