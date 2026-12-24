"""Static security checks for signup/login OTP lifecycle."""
import pathlib

REPO = pathlib.Path(__file__).resolve().parents[2]
SEND = (REPO / "supabase/functions/send-otp/index.ts").read_text(encoding="utf-8")
OTP_MIGRATION = (REPO / "supabase/migrations/20261225110000_harden_otp_verification.sql").read_text(encoding="utf-8")
OTP_UI = (REPO / "src/components/auth/OTPVerification.tsx").read_text(encoding="utf-8")


def test_otp_codes_are_server_generated_and_rate_limited_fail_closed():
    assert "generate_otp" in SEND
    assert "Never accept a caller-supplied code" in SEND
    assert "OTP rate limiter unavailable" in SEND
    assert "OTP verification service is temporarily unavailable" in SEND


def test_otp_storage_is_not_client_writable():
    assert 'DROP POLICY IF EXISTS "Anyone can insert OTPs"' in OTP_MIGRATION
    assert "REVOKE ALL ON public.user_otps FROM PUBLIC, anon, authenticated" in OTP_MIGRATION
    assert "GRANT EXECUTE ON FUNCTION public.generate_otp(TEXT, UUID, TEXT) TO service_role" in OTP_MIGRATION


def test_verification_attempts_are_limited_and_single_use():
    assert "p_otp_code IS NULL" in OTP_MIGRATION
    assert "attempts < 5" in OTP_MIGRATION
    assert "SET attempts = attempts + 1" in OTP_MIGRATION
    assert "SET verified = true" in OTP_MIGRATION
    assert "GRANT EXECUTE ON FUNCTION public.verify_otp(TEXT, TEXT, TEXT) TO anon, authenticated, service_role" in OTP_MIGRATION


def test_signup_otp_confirms_supabase_auth_email():
    assert "IF p_otp_type = 'signup' THEN" in OTP_MIGRATION
    assert "UPDATE auth.users" in OTP_MIGRATION
    assert "email_confirmed_at = COALESCE(email_confirmed_at, NOW())" in OTP_MIGRATION


def test_ui_calls_verification_rpc_and_limits_code_to_six_digits():
    assert "supabase.rpc('verify_otp'" in OTP_UI
    assert "slice(0, 6)" in OTP_UI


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
