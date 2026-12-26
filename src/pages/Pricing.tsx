import { Navbar } from "@/components/landing/Navbar";
import { PricingSection } from "@/components/landing/PricingSection";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { SignupDialog } from "@/components/auth/SignupDialog";
import { supabase } from "@/integrations/supabase/client";
import { useNavigate } from "react-router-dom";

const Pricing = () => {
  const [searchParams] = useSearchParams();
  const [showSignup, setShowSignup] = useState(false);
  const [selectedPlan, setSelectedPlan] = useState<string>("");
  const navigate = useNavigate();

  useEffect(() => {
    let cancelled = false;
    const openPlanFlow = async () => {
      const plan = searchParams.get("plan");
      if (!plan) return;

      const { data: { user } } = await supabase.auth.getUser();
      if (cancelled) return;

      if (user) {
        // Existing customers must use the authenticated subscription flow;
        // never send them through SignupDialog and create a duplicate account.
        navigate("/dashboard", { replace: true });
        return;
      }

      setSelectedPlan(plan);
      setShowSignup(true);
    };

    void openPlanFlow();
    return () => {
      cancelled = true;
    };
  }, [searchParams, navigate]);

  return (
    <div className="min-h-screen">
      <Navbar />
      <div className="pt-24">
        <PricingSection />
      </div>

      <SignupDialog 
        open={showSignup} 
        onOpenChange={setShowSignup}
        planName={selectedPlan}
      />
    </div>
  );
};

export default Pricing;
