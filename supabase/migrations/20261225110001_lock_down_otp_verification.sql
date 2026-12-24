-- OTPs are secrets. Only service-role edge functions may generate or
-- verify them. Browser/anon clients must never read, insert, mutate or verify
-- OTP rows directly.
ALTER TABLE public.user_otps
  ADD COLUMN IF NOT EXISTS attempts SMALLINT NOT NULL DEFAULT 0;

ALTER TABLE public.user_otps
  DROP CONSTRAINT IF EXISTS user_otps_otp_type_check;

ALTER TABLE public.user_otps
  ADD CONSTRAINT user_otps_otp_type_check
  CHECK (otp_type IN ('signup', 'login', 'admin_login', 'forgot-password'));

DROP POLICY IF EXISTS "Anyone can insert OTPs" ON public.user_otps;
DROP POLICY IF EXISTS "Users can view own OTPs" ON public.user_otps;
DROP POLICY IF EXISTS "Users can update own OTPs" ON public.user_otps;

REVOKE ALL ON TABLE public.user_otps FROM PUBLIC, anon, authenticated;
GRANT ALL ON TABLE public.user_otps TO service_role;
REVOKE ALL ON FUNCTION public.generate_otp(text, uuid, text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.verify_otp(text, text, text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.cleanup_expired_otps() FROM PUBLIC, anon, authenticated;

CREATE OR REPLACE FUNCTION public.generate_otp(
  p_email TEXT,
  p_user_id UUID DEFAULT NULL,
  p_otp_type TEXT DEFAULT 'signup'
)
RETURNS TABLE(otp_code TEXT, expires_at TIMESTAMPTZ)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
  v_otp TEXT;
  v_expires_at TIMESTAMPTZ;
  v_random BIGINT;
  v_random_uuid UUID;
  v_target_user_id UUID;
BEGIN
  IF p_email IS NULL OR length(trim(p_email)) = 0 THEN
    RAISE EXCEPTION 'email is required';
  END IF;
  IF p_otp_type NOT IN ('signup', 'login', 'admin_login', 'forgot-password') THEN
    RAISE EXCEPTION 'unsupported OTP purpose';
  END IF;

  -- Do not issue administrative verification codes to non-admin addresses.
  IF p_otp_type = 'admin_login' THEN
    SELECT id INTO v_target_user_id
    FROM auth.users
    WHERE lower(email) = lower(trim(p_email))
    LIMIT 1;

    IF v_target_user_id IS NULL OR NOT public.has_role(v_target_user_id, 'admin') THEN
      RAISE EXCEPTION 'Unable to process this request';
    END IF;
    IF p_user_id IS NULL THEN
      p_user_id := v_target_user_id;
    END IF;
  END IF;

  v_random_uuid := gen_random_uuid();
  v_random :=
    ((get_byte(uuid_send(v_random_uuid), 0)::BIGINT << 24) |
     (get_byte(uuid_send(v_random_uuid), 1)::BIGINT << 16) |
     (get_byte(uuid_send(v_random_uuid), 2)::BIGINT << 8) |
      get_byte(uuid_send(v_random_uuid), 3)::BIGINT) % 1000000;
  v_otp := LPAD(v_random::TEXT, 6, '0');
  v_expires_at := now() + INTERVAL '2 minutes';

  DELETE FROM public.user_otps
  WHERE lower(email) = lower(trim(p_email))
    AND verified = false
    AND otp_type = p_otp_type;

  INSERT INTO public.user_otps (user_id, email, otp_code, otp_type, expires_at, attempts)
  VALUES (p_user_id, lower(trim(p_email)), v_otp, p_otp_type, v_expires_at, 0);

  RETURN QUERY SELECT v_otp, v_expires_at;
END;
$$;

CREATE OR REPLACE FUNCTION public.verify_otp_secure(
  p_email TEXT,
  p_otp_code TEXT,
  p_otp_type TEXT
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
  v_id UUID;
BEGIN
  IF p_email IS NULL OR p_otp_code IS NULL
     OR p_otp_code !~ '^[0-9]{6}$'
     OR p_otp_type NOT IN ('signup', 'login', 'admin_login', 'forgot-password') THEN
    RETURN false;
  END IF;

  SELECT id INTO v_id
  FROM public.user_otps
  WHERE lower(email) = lower(trim(p_email))
    AND otp_code = p_otp_code
    AND otp_type = p_otp_type
    AND verified = false
    AND expires_at > now()
    AND attempts < 5
  ORDER BY created_at DESC
  LIMIT 1
  FOR UPDATE;

  IF v_id IS NULL THEN
    UPDATE public.user_otps
    SET attempts = attempts + 1
    WHERE lower(email) = lower(trim(p_email))
      AND otp_type = p_otp_type
      AND verified = false
      AND expires_at > now()
      AND attempts < 5;
    RETURN false;
  END IF;

  -- Supabase password sign-in rejects users whose email_confirmed_at is
  -- still NULL. The signup OTP is the email-verification proof, so confirm
  -- the corresponding auth user in this same transaction before consuming it.
  IF p_otp_type = 'signup' THEN
    UPDATE auth.users
    SET email_confirmed_at = COALESCE(email_confirmed_at, now())
    WHERE lower(email) = lower(trim(p_email));

    IF NOT FOUND THEN
      RETURN false;
    END IF;
  END IF;

  UPDATE public.user_otps SET verified = true WHERE id = v_id;
  RETURN true;
END;
$$;

REVOKE ALL ON FUNCTION public.generate_otp(text, uuid, text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.verify_otp_secure(text, text, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.generate_otp(text, uuid, text) TO service_role;
GRANT EXECUTE ON FUNCTION public.verify_otp_secure(text, text, text) TO service_role;
