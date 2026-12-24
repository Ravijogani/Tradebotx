-- Harden custom OTP delivery and verification for signup/login.
-- The generation RPC returns the secret code, so only the service role may call it.
ALTER TABLE public.user_otps
  ADD COLUMN IF NOT EXISTS attempts INTEGER NOT NULL DEFAULT 0;

-- OTP rows must never be client-writable: otherwise an attacker could insert
-- a known code for another person's email and satisfy verify_otp themselves.
DROP POLICY IF EXISTS "Anyone can insert OTPs" ON public.user_otps;
DROP POLICY IF EXISTS "Users can view own OTPs" ON public.user_otps;
DROP POLICY IF EXISTS "Users can update own OTPs" ON public.user_otps;
REVOKE ALL ON public.user_otps FROM PUBLIC, anon, authenticated;
GRANT ALL ON public.user_otps TO service_role;

ALTER TABLE public.user_otps
  DROP CONSTRAINT IF EXISTS user_otps_otp_type_check;

ALTER TABLE public.user_otps
  ADD CONSTRAINT user_otps_otp_type_check
  CHECK (otp_type IN ('signup', 'login', 'admin_login', 'forgot-password'));

CREATE OR REPLACE FUNCTION public.generate_otp(
  p_email TEXT,
  p_user_id UUID DEFAULT NULL,
  p_otp_type TEXT DEFAULT 'signup'
)
RETURNS TABLE(otp_code TEXT, expires_at TIMESTAMPTZ)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $function$
DECLARE
  v_otp TEXT;
  v_expires_at TIMESTAMPTZ;
  v_email TEXT;
BEGIN
  v_email := lower(trim(p_email));
  IF v_email = '' OR p_otp_type NOT IN ('signup', 'login', 'admin_login', 'forgot-password') THEN
    RAISE EXCEPTION 'Invalid OTP request';
  END IF;

  v_otp := LPAD(FLOOR(RANDOM() * 1000000)::TEXT, 6, '0');
  v_expires_at := NOW() + INTERVAL '2 minutes';

  DELETE FROM public.user_otps
  WHERE lower(email) = v_email
    AND verified = false
    AND otp_type = p_otp_type;

  INSERT INTO public.user_otps (user_id, email, otp_code, otp_type, expires_at, attempts)
  VALUES (p_user_id, v_email, v_otp, p_otp_type, v_expires_at, 0);

  RETURN QUERY SELECT v_otp, v_expires_at;
END;
$function$;

REVOKE ALL ON FUNCTION public.generate_otp(TEXT, UUID, TEXT) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.generate_otp(TEXT, UUID, TEXT) TO service_role;

CREATE OR REPLACE FUNCTION public.verify_otp(
  p_email TEXT,
  p_otp_code TEXT,
  p_otp_type TEXT
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public'
AS $function$
DECLARE
  v_otp_id UUID;
  v_expected_code TEXT;
  v_email TEXT;
BEGIN
  v_email := lower(trim(p_email));
  IF v_email IS NULL OR v_email = ''
     OR p_otp_code IS NULL OR p_otp_code !~ '^[0-9]{6}

  SELECT id, otp_code
    INTO v_otp_id, v_expected_code
  FROM public.user_otps
  WHERE lower(email) = v_email
    AND otp_type = p_otp_type
    AND verified = false
    AND expires_at > NOW()
    AND attempts < 5
  ORDER BY created_at DESC
  LIMIT 1
  FOR UPDATE;

  IF NOT FOUND THEN
    RETURN FALSE;
  END IF;

  UPDATE public.user_otps
  SET attempts = attempts + 1
  WHERE id = v_otp_id;

  IF v_expected_code <> p_otp_code THEN
    RETURN FALSE;
  END IF;

  UPDATE public.user_otps
  SET verified = true
  WHERE id = v_otp_id;

  -- Supabase Auth blocks password sign-in while email_confirmed_at is NULL.
  -- Our signup OTP is the email-verification proof, so synchronize the Auth
  -- user record only after the correct signup OTP is accepted.
  IF p_otp_type = 'signup' THEN
    UPDATE auth.users
    SET email_confirmed_at = COALESCE(email_confirmed_at, NOW()),
        updated_at = NOW()
    WHERE lower(email) = v_email;
  END IF;

  RETURN TRUE;
END;
$function$;

REVOKE ALL ON FUNCTION public.verify_otp(TEXT, TEXT, TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.verify_otp(TEXT, TEXT, TEXT) TO anon, authenticated, service_role;

     OR p_otp_type IS NULL
     OR p_otp_type NOT IN ('signup', 'login', 'admin_login', 'forgot-password') THEN
    RETURN FALSE;
  END IF;

  SELECT id, otp_code
    INTO v_otp_id, v_expected_code
  FROM public.user_otps
  WHERE lower(email) = v_email
    AND otp_type = p_otp_type
    AND verified = false
    AND expires_at > NOW()
    AND attempts < 5
  ORDER BY created_at DESC
  LIMIT 1
  FOR UPDATE;

  IF NOT FOUND THEN
    RETURN FALSE;
  END IF;

  UPDATE public.user_otps
  SET attempts = attempts + 1
  WHERE id = v_otp_id;

  IF v_expected_code <> p_otp_code THEN
    RETURN FALSE;
  END IF;

  UPDATE public.user_otps
  SET verified = true
  WHERE id = v_otp_id;

  -- Supabase Auth blocks password sign-in while email_confirmed_at is NULL.
  -- Our signup OTP is the email-verification proof, so synchronize the Auth
  -- user record only after the correct signup OTP is accepted.
  IF p_otp_type = 'signup' THEN
    UPDATE auth.users
    SET email_confirmed_at = COALESCE(email_confirmed_at, NOW()),
        updated_at = NOW()
    WHERE lower(email) = v_email;
  END IF;

  RETURN TRUE;
END;
$function$;

REVOKE ALL ON FUNCTION public.verify_otp(TEXT, TEXT, TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.verify_otp(TEXT, TEXT, TEXT) TO anon, authenticated, service_role;
