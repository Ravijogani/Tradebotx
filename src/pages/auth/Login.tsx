import { useState } from "react";
import { useNavigate, Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { supabase } from "@/integrations/supabase/client";
import { useToast } from "@/hooks/use-toast";
import { Loader2 } from "lucide-react";
import { OTPVerification } from "@/components/auth/OTPVerification";
import logo from "@/assets/tradebotx-logo.png";
import logoWhite from "@/assets/tradebotx-logo-white.png";
import { useTheme } from "@/components/theme-provider";
import { Checkbox } from "@/components/ui/checkbox";

const Login = () => {
  const [loading, setLoading] = useState(false);
  const [showOTPVerification, setShowOTPVerification] = useState(false);
  const [otpType, setOtpType] = useState<"login" | "signup">("login");
  const [showForgotPassword, setShowForgotPassword] = useState(false);
  const [userEmail, setUserEmail] = useState("");
  const [rememberMe, setRememberMe] = useState(false);
  const [formData, setFormData] = useState({
    email: "",
    password: "",
  });
  const navigate = useNavigate();
  const { toast } = useToast();
  const { theme } = useTheme();

  // Determine which logo to use based on theme
  const getEffectiveTheme = () => {
    if (theme === "light") return "light";
    if (theme === "dark") return "dark";
    if (theme === "system") {
      return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    }
    return "dark";
  };

  const currentLogo = getEffectiveTheme() === "light" ? logo : logoWhite;

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);

    try {
      // First verify credentials
      const { data, error } = await supabase.auth.signInWithPassword({
        email: formData.email,
        password: formData.password,
      });

      if (error) {
        const authError = error as { code?: string };
        if (authError.code === "email_not_confirmed") {
          // A signup can exist without confirmed email if the original OTP
          // delivery failed. Let the owner resend the signup-verification
          // code from Login rather than trapping the account in a dead end.
          const { error: resendError } = await supabase.functions.invoke("send-otp", {
            body: { email: formData.email, otpType: "signup" },
          });
          if (resendError) throw new Error("Email is not verified and a new verification code could not be sent. Please try again shortly.");
          setUserEmail(formData.email);
          setOtpType("signup");
          setShowOTPVerification(true);
          toast({
            title: "Verify your email",
            description: "We sent a new signup verification code to your email.",
          });
          return;
        }
        throw error;
      }

      if (data.user) {
        // Password verification must never leave an authenticated session
        // behind while the second factor is pending. Clear the local session
        // BEFORE sending the OTP, so an SMTP/rate-limit failure cannot bypass
        // the OTP gate and leave the user signed in.
        const { error: signOutError } = await supabase.auth.signOut({ scope: 'local' });
        const { data: sessionCheck, error: sessionCheckError } = await supabase.auth.getSession();
        if (sessionCheckError || sessionCheck.session) {
          throw new Error('Could not clear the temporary login session. Please retry before continuing.');
        }
        if (signOutError) {
          console.warn('Temporary login session was cleared locally, but remote sign-out reported:', signOutError);
        }

        // Only after confirming there is no local authenticated session do we
        // issue the second-factor code.
        const { error: otpError } = await supabase.functions.invoke('send-otp', {
          body: {
            email: formData.email,
            otpType: 'login'
          }
        });

        if (otpError) {
          console.error('OTP sending error:', otpError);
          throw new Error('Failed to send verification code. Please try signing in again.');
        }

        setUserEmail(formData.email);
        setOtpType("login");
        setShowOTPVerification(true);

        toast({
          title: "Verification code sent!",
          description: "Please check your email for the OTP",
        });
      }
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      toast({
        title: "Login failed",
        description: message,
        variant: "destructive",
      });
    } finally {
      setLoading(false);
    }
  };

  const handleOTPVerified = async () => {
    // Sign in again after OTP verification
    const { data, error } = await supabase.auth.signInWithPassword({
      email: formData.email,
      password: formData.password,
    });

    if (error) {
      toast({
        title: "Error",
        description: error.message,
        variant: "destructive",
      });
      return;
    }

    if (data.user) {
      toast({
        title: "Welcome back!",
        description: "Successfully logged in to your account.",
      });
      navigate("/dashboard");
    }
  };

  const handleForgotPassword = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!formData.email) {
      toast({
        title: "Email required",
        description: "Please enter your email address",
        variant: "destructive",
      });
      return;
    }

    setLoading(true);
    try {
      const { error } = await supabase.auth.resetPasswordForEmail(formData.email, {
        redirectTo: `${window.location.origin}/auth/reset-password`,
      });

      if (error) throw error;

      toast({
        title: "Check your email",
        description: "We've sent you a password reset link",
      });
      setShowForgotPassword(false);
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      toast({
        title: "Error",
        description: message,
        variant: "destructive",
      });
    } finally {
      setLoading(false);
    }
  };

  if (showOTPVerification) {
    return (
      <OTPVerification
        open={true}
        onOpenChange={(open) => {
          if (!open) {
            setShowOTPVerification(false);
            setUserEmail("");
          }
        }}
        email={userEmail}
        otpType={otpType}
        onVerified={handleOTPVerified}
      />
    );
  }

  if (showForgotPassword) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-primary/10 via-background to-accent/10 p-4">
        <Card className="w-full max-w-md shadow-premium">
          <CardHeader className="space-y-4 text-center">
            <Link to="/" className="flex items-center gap-2 justify-center">
              <img 
                src={currentLogo} 
                alt="TradeBotX" 
                className="h-16 w-auto object-contain"
              />
            </Link>
            <CardTitle className="text-2xl">Reset Password</CardTitle>
            <CardDescription>Enter your email to receive a password reset link</CardDescription>
          </CardHeader>

          <CardContent>
            <form onSubmit={handleForgotPassword} className="space-y-4">
              <div className="space-y-2">
                <Label htmlFor="reset-email">Email</Label>
                <Input
                  id="reset-email"
                  type="email"
                  placeholder="john@example.com"
                  value={formData.email}
                  onChange={(e) => setFormData({ ...formData, email: e.target.value })}
                  required
                />
              </div>

              <Button type="submit" className="w-full bg-gradient-hero shadow-glow" disabled={loading}>
                {loading ? (
                  <>
                    <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                    Sending...
                  </>
                ) : (
                  "Send Reset Link"
                )}
              </Button>

              <Button
                type="button"
                variant="ghost"
                className="w-full"
                onClick={() => setShowForgotPassword(false)}
              >
                Back to Login
              </Button>
            </form>
          </CardContent>
        </Card>
      </div>
    );
  }

  return (
    <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-primary/10 via-background to-accent/10 p-4">
      <Card className="w-full max-w-md shadow-premium">
        <CardHeader className="space-y-4 text-center">
          <Link to="/" className="flex items-center gap-2 justify-center">
            <img 
              src={currentLogo} 
              alt="TradeBotX" 
              className="h-16 w-auto object-contain"
            />
          </Link>
          <CardTitle className="text-2xl">Welcome Back</CardTitle>
          <CardDescription>Sign in to your TradeBotX account</CardDescription>
        </CardHeader>

        <CardContent>
          <form onSubmit={handleLogin} className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="email">Email</Label>
              <Input
                id="email"
                type="email"
                placeholder="john@example.com"
                value={formData.email}
                onChange={(e) => setFormData({ ...formData, email: e.target.value })}
                required
              />
            </div>

            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <Label htmlFor="password">Password</Label>
                <button
                  type="button"
                  onClick={() => setShowForgotPassword(true)}
                  className="text-xs text-accent hover:underline"
                >
                  Forgot password?
                </button>
              </div>
              <Input
                id="password"
                type="password"
                placeholder="••••••••"
                value={formData.password}
                onChange={(e) => setFormData({ ...formData, password: e.target.value })}
                required
              />
            </div>

            <div className="flex items-center space-x-2">
              <Checkbox
                id="remember"
                checked={rememberMe}
                onCheckedChange={(checked) => setRememberMe(checked as boolean)}
              />
              <label
                htmlFor="remember"
                className="text-sm font-medium leading-none peer-disabled:cursor-not-allowed peer-disabled:opacity-70"
              >
                Remember me
              </label>
            </div>

            <Button type="submit" className="w-full bg-gradient-hero shadow-glow" disabled={loading}>
              {loading ? (
                <>
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                  Signing in...
                </>
              ) : (
                "Sign In"
              )}
            </Button>

            <div className="text-center text-sm text-muted-foreground">
              Don't have an account?{" "}
              <Link to="/pricing" className="text-accent hover:underline font-medium">
                Sign up
              </Link>
            </div>
          </form>
        </CardContent>
      </Card>
    </div>
  );
};

export default Login;
