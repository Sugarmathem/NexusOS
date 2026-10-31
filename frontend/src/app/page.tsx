import Link from 'next/link';
import { ArrowRight, Truck } from 'lucide-react';
import Sidebar from '@/components/Sidebar';
import MagicBento from '@/components/MagicBento/MagicBento';
import StrokeText from '@/components/StrokeText';
export default function Home() {
  return (
    <div className="flex min-h-screen text-emerald-950 font-sans">
      
      {/* Sidebar */}
      <Sidebar />
      
      {/* Main Content Area */}
      {/* Margin-left adjusts dynamically based on sidebar state for smooth UX */}
      <main 
        className="ml-[280px] flex-1"
      >
        <div className="mx-auto max-w-7xl p-8 pb-36">
          
          {/* HEADER PLACEHOLDER - READY FOR CUSTOM CODE */}
          <header className="mb-8">
            <div className="flex h-40 items-center justify-center">
              <StrokeText
                text="Fleet Overview"
                strokeColor="#166534"
                fillColor="#14532d"
                strokeWidth={1.4}
                drawDuration={1.6}
                fillDelay={0.2}
                stagger={0.05}
                ease="power2.out"
                trigger="mount"
                fillMode="fade"
                fontSize={110}
                fontWeight={800}
                letterSpacing={0}
              />
            </div>
          </header>

          <MagicBento />
        </div>
      </main>
      <nav className="fleet-glass-dock" aria-label="Fleet shortcuts">
        <Link href="/fleet" className="fleet-glass-dock__link">
          <span className="fleet-glass-dock__icon">
            <Truck size={22} aria-hidden="true" />
          </span>
          <span className="fleet-glass-dock__label">View Active Fleet</span>
          <ArrowRight className="fleet-glass-dock__arrow" size={18} aria-hidden="true" />
        </Link>
      </nav>
    </div>
  );
}