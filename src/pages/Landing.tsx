import { Navbar } from "@/components/landing/Navbar";
import { Hero } from "@/components/landing/Hero";
import { Features } from "@/components/landing/Features";
import { HowItWorks } from "@/components/landing/HowItWorks";
import { Stats } from "@/components/landing/Stats";
import { TechnicalSpecs } from "@/components/landing/TechnicalSpecs";
import { Integrations } from "@/components/landing/Integrations";
import { TrustTransparency } from "@/components/landing/TrustTransparency";
import { LivePerformance } from "@/components/landing/LivePerformance";
import { PricingSection } from "@/components/landing/PricingSection";
import { FAQ } from "@/components/landing/FAQ";
import { SupportContact } from "@/components/landing/SupportContact";
import { Footer } from "@/components/landing/Footer";
import { SEOHead } from "@/components/SEOHead";
import { useScrollAnimation } from "@/hooks/useScrollAnimation";
import { ScrollProgress } from "@/components/ui/scroll-progress";
import { useHashScroll } from "@/components/ScrollLink";
import { TelegramFAB } from "@/components/TelegramFAB";

const Landing = () => {
  useHashScroll(); // Enable hash scroll on mount
  
  const featuresAnimation = useScrollAnimation({ threshold: 0.2 });
  const howItWorksAnimation = useScrollAnimation({ threshold: 0.2 });
  const statsAnimation = useScrollAnimation({ threshold: 0.3 });
  const techSpecsAnimation = useScrollAnimation({ threshold: 0.2 });
  const integrationsAnimation = useScrollAnimation({ threshold: 0.2 });
  const trustAnimation = useScrollAnimation({ threshold: 0.2 });
  const performanceAnimation = useScrollAnimation({ threshold: 0.2 });
  const pricingAnimation = useScrollAnimation({ threshold: 0.2 });
  const faqAnimation = useScrollAnimation({ threshold: 0.2 });
  const supportAnimation = useScrollAnimation({ threshold: 0.2 });
  const structuredData = {
    "@context": "https://schema.org",
    "@type": "SoftwareApplication",
    "name": "TradeBotX MT5 Trading Automation",
    "applicationCategory": "FinanceApplication",
    "operatingSystem": "Web",
    "description": "MT5-connected trading automation for Gold, Forex and broker-supported crypto instruments, with strategy access controls and demo-first forward testing.",
    "url": "https://tradebotx.pro/",
    "offers": [
      {
        "@type": "Offer",
        "name": "Free Plan",
        "description": "Free access with the strategy allowance and features shown on the pricing page.",
        "price": "0",
        "priceCurrency": "INR"
      },
      {
        "@type": "Offer",
        "name": "Pro Plan",
        "description": "Up to five concurrent strategies, subject to strategy eligibility.",
        "price": "99",
        "priceCurrency": "INR"
      },
      {
        "@type": "Offer",
        "name": "Enterprise Plan",
        "description": "Higher strategy allowance and enterprise features.",
        "price": "299",
        "priceCurrency": "INR"
      }
    ],
    "featureList": [
      "MetaTrader 5 integration",
      "Gold and Forex strategy automation",
      "Broker-supported crypto instruments",
      "Server-side strategy and plan entitlements",
      "Account risk guardrails",
      "Trade monitoring and reporting",
      "Telegram notifications",
      "Demo-account forward testing"
    ]
  };

  return (
    <div className="min-h-screen">
      <ScrollProgress />
      <SEOHead
        title="TradeBotX | MT5 Trading Automation for Gold, Forex & Supported Crypto"
        description="Explore MT5-connected trading automation for Gold, Forex and broker-supported crypto, with strategy access controls, risk guardrails and demo-first forward testing. Trading involves risk."
        keywords="TradeBotX, MetaTrader 5 automation, Gold trading strategies, Forex trading automation, MT5 crypto instruments, demo forward testing, algorithmic trading risk controls"
        structuredData={structuredData}
      />
      <Navbar />
      <Hero />
      <section ref={statsAnimation.ref} className={`scroll-animate ${statsAnimation.isVisible ? 'visible' : ''}`}>
        <Stats />
      </section>
      <section ref={featuresAnimation.ref} className={`scroll-animate ${featuresAnimation.isVisible ? 'visible' : ''}`}>
        <Features />
      </section>
      <section ref={howItWorksAnimation.ref} className={`scroll-animate ${howItWorksAnimation.isVisible ? 'visible' : ''}`}>
        <HowItWorks />
      </section>
      <section ref={techSpecsAnimation.ref} className={`scroll-animate ${techSpecsAnimation.isVisible ? 'visible' : ''}`}>
        <TechnicalSpecs />
      </section>
      <section ref={integrationsAnimation.ref} className={`scroll-animate ${integrationsAnimation.isVisible ? 'visible' : ''}`}>
        <Integrations />
      </section>
      <section ref={trustAnimation.ref} className={`scroll-animate ${trustAnimation.isVisible ? 'visible' : ''}`}>
        <TrustTransparency />
      </section>
      <section ref={performanceAnimation.ref} className={`scroll-animate ${performanceAnimation.isVisible ? 'visible' : ''}`}>
        <LivePerformance />
      </section>
      <section ref={pricingAnimation.ref} className={`scroll-animate ${pricingAnimation.isVisible ? 'visible' : ''}`}>
        <PricingSection />
      </section>
      <section ref={faqAnimation.ref} className={`scroll-animate ${faqAnimation.isVisible ? 'visible' : ''}`}>
        <FAQ />
      </section>
      <section ref={supportAnimation.ref} className={`scroll-animate ${supportAnimation.isVisible ? 'visible' : ''}`}>
        <SupportContact />
      </section>
      <Footer />
      <TelegramFAB />
    </div>
  );
};

export default Landing;
