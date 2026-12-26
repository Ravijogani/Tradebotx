const stats = [
  { value: "MT5", label: "Execution Platform" },
  { value: "Gold", label: "Initial Market Focus" },
  { value: "Forex", label: "Supported Instruments" },
  { value: "Demo First", label: "Forward-Testing Approach" },
];

export const Stats = () => {
  return (
    <section className="py-16 bg-gradient-to-r from-primary/10 via-accent/10 to-primary/10 border-y border-border/50">
      <div className="container mx-auto px-4">
        <div className="hidden md:grid grid-cols-4 gap-8">
          {stats.map((stat) => (
            <div key={stat.label} className="text-center">
              <div className="text-3xl md:text-4xl font-bold bg-gradient-to-r from-primary to-accent bg-clip-text text-transparent mb-2">
                {stat.value}
              </div>
              <div className="text-muted-foreground font-medium">{stat.label}</div>
            </div>
          ))}
        </div>
        <div className="md:hidden overflow-x-auto snap-x snap-mandatory scrollbar-hide">
          <div className="flex gap-6 pb-4">
            {stats.map((stat) => (
              <div key={stat.label} className="flex-shrink-0 w-[calc(50vw-2rem)] snap-center text-center">
                <div className="text-3xl font-bold bg-gradient-to-r from-primary to-accent bg-clip-text text-transparent mb-2">
                  {stat.value}
                </div>
                <div className="text-muted-foreground font-medium text-sm">{stat.label}</div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
};
