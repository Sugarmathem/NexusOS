'use client';

import { useState } from 'react';
import { signIn } from 'next-auth/react';
import { useRouter } from 'next/navigation';
import { Lock, Mail, User, UserCheck, UserPlus } from 'lucide-react';
import { Poppins } from 'next/font/google';

const poppins = Poppins({
  weight: ['400', '500', '600'],
  subsets: ['latin'],
  display: 'swap',
});

type View = 'signin' | 'signup';

export default function LoginPage() {
  const [activeView, setActiveView] = useState<View>('signin');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const router = useRouter();

  const selectView = (view: View) => {
    setActiveView(view);
    setError(null);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsLoading(true);
    setError(null);

    try {
      const res = await signIn('credentials', {
        email,
        password,
        redirect: false, // Handle redirection manually
      });

      if (res?.error) {
        setError('Invalid credentials');
        setIsLoading(false);
      } else {
        router.push('/'); // Redirect to dashboard on success
      }
    } catch {
      setError('Something went wrong. Please try again.');
      setIsLoading(false);
    }
  };

  const handleSignup = (e: React.FormEvent) => {
    e.preventDefault();
    setError('Sign-up is not available in this MVP. Sign in with your operator credentials.');
  };

  // Sliding panel positions from the original main.js, driven by React state.
  const cardVars = {
    '--forms': activeView === 'signin' ? '0' : '-100%',
    '--hero': activeView === 'signin' ? '0' : '-100%',
    '--active': activeView === 'signin' ? '33.33%' : '66.66%',
  } as React.CSSProperties;

  return (
    <div className={`${poppins.className} grid min-h-screen place-items-center overflow-hidden bg-[#f0f7ff] dark:bg-slate-950 p-4`}>
      <div
        style={cardVars}
        className="flex h-[680px] w-[80%] max-w-[660px] flex-col rounded-3xl bg-white dark:bg-slate-900 p-1.5 shadow-[0_12px_80px_rgba(95,98,255,0.08)] md:h-[400px] md:w-[660px] md:flex-row md:p-0"
      >
        {/* Card nav — vertical rail on desktop, horizontal tabs on mobile */}
        <ul className="relative mb-3 flex h-24 items-stretch md:mb-0 md:h-full md:w-[148px] md:flex-col md:self-stretch">
          <li className="flex flex-1 items-center justify-center">
            <div className="grid h-10 w-10 place-items-center rounded-xl bg-[#6577ff] text-sm font-semibold text-white">
              N
            </div>
          </li>
          {/* Active bar indicator */}
          <span
            aria-hidden="true"
            className="absolute left-[var(--active,33.33%)] top-[calc(100%-4px)] h-1 w-1/3 transition-all duration-[400ms] ease-in-out after:absolute after:left-1/2 after:top-0 after:h-1 after:w-[60px] after:-translate-x-1/2 after:rounded-t-lg after:bg-[#6577ff] after:content-[''] md:left-0 md:top-[var(--active,33.33%)] md:h-1/3 md:w-auto md:after:left-0 md:after:top-1/2 md:after:h-[60px] md:after:w-1.5 md:after:-translate-x-0 md:after:-translate-y-1/2 md:after:rounded-l-none md:after:rounded-r-lg"
          />
          <li className="flex flex-1 items-center justify-center">
            <button
              type="button"
              onClick={() => selectView('signin')}
              className={`flex h-full w-full flex-col items-center justify-center gap-1.5 bg-transparent transition duration-300 ${
                activeView === 'signin'
                  ? 'text-[#5768ea]'
                  : 'text-[#abaab8] hover:text-[#5768ea] hover:opacity-70'
              }`}
            >
              <UserCheck size={20} />
              <span>Sign In</span>
            </button>
          </li>
          <li className="flex flex-1 items-center justify-center">
            <button
              type="button"
              onClick={() => selectView('signup')}
              className={`flex h-full w-full flex-col items-center justify-center gap-1.5 bg-transparent transition duration-300 ${
                activeView === 'signup'
                  ? 'text-[#5768ea]'
                  : 'text-[#abaab8] hover:text-[#5768ea] hover:opacity-70'
              }`}
            >
              <UserPlus size={20} />
              <span>Sign Up</span>
            </button>
          </li>
        </ul>

        {/* Hero panel */}
        <div className="relative flex h-[180px] flex-col justify-end overflow-hidden rounded-[28px] bg-[#6577ff] md:my-[-30px] md:h-auto md:flex-[0_0_300px]">
          <div className="absolute left-0 right-0 top-[var(--hero,0)] transition-all duration-500 ease-in-out">
            <div className="flex w-full flex-row-reverse items-center justify-center px-3 md:h-[460px] md:flex-col md:items-center md:p-0">
              <div className="flex-[1_0_auto] md:flex-none">
                <h2 className="text-center font-normal text-[#f9f9f9]">Welcome Back.</h2>
                <h3 className="text-center text-[13px] font-normal text-[#f9f9f9] opacity-75">
                  Please enter your credentials.
                </h3>
              </div>
              <UserCheck className="h-20 w-20 text-white md:h-40 md:w-40" strokeWidth={1.25} aria-hidden="true" />
            </div>
            <div className="flex w-full flex-row-reverse items-center justify-center px-3 md:h-[460px] md:flex-col md:items-center md:p-0">
              <div className="flex-[1_0_auto] md:flex-none">
                <h2 className="text-center font-normal text-[#f9f9f9]">Sign Up Now.</h2>
                <h3 className="text-center text-[13px] font-normal text-[#f9f9f9] opacity-75">
                  Join the crowd and get started.
                </h3>
              </div>
              <UserPlus className="h-20 w-20 text-white md:h-40 md:w-40" strokeWidth={1.25} aria-hidden="true" />
            </div>
          </div>
        </div>

        {/* Form panel */}
        <div className="relative h-[400px] overflow-hidden p-6 md:w-[400px] md:p-0">
          <div className="absolute left-[var(--forms,0)] top-0 flex h-full w-[200%] transition-all duration-500 ease-in-out md:left-auto md:top-[var(--forms,0)] md:h-[200%] md:w-auto md:flex-col">
            {/* Sign-in form */}
            <form onSubmit={handleSubmit} className="flex h-[400px] w-full flex-col justify-center gap-2 px-6 pb-6 md:p-6">
              <p className="text-xs">
                {'Don\u2019t have an account? '}
                <button type="button" onClick={() => selectView('signup')} className="text-[#6577ff]">
                  Sign Up
                </button>
                .
              </p>
              <label htmlFor="email" className="text-[13px] text-[#747b92] dark:text-slate-400">
                {' '}
                Email{' '}
              </label>
              <div className="relative">
                <input
                  id="email"
                  name="email"
                  type="email"
                  autoComplete="email"
                  required
                  placeholder="youremail@gmail.com"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="peer h-11 w-full rounded-[10px] border-0 bg-[#f2f3fd] dark:bg-slate-800 px-3 focus:outline-2 focus:outline-[#6577ff] placeholder:text-[#bdbcd2]"
                />
                <Mail
                  className="absolute right-3 top-1/2 h-5 w-5 -translate-y-1/2 text-[#747b92] dark:text-slate-400 transition duration-300 peer-focus:text-[#5768ea]"
                  aria-hidden="true"
                />
              </div>

              <label htmlFor="password" className="text-[13px] text-[#747b92] dark:text-slate-400">
                {' '}
                Password{' '}
              </label>
              <div className="relative">
                <input
                  id="password"
                  name="password"
                  type="password"
                  autoComplete="current-password"
                  required
                  placeholder="●●●●●●●●●●●●●●●"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="peer h-11 w-full rounded-[10px] border-0 bg-[#f2f3fd] dark:bg-slate-800 px-3 focus:outline-2 focus:outline-[#6577ff] placeholder:text-[#bdbcd2]"
                />
                <Lock
                  className="absolute right-3 top-1/2 h-5 w-5 -translate-y-1/2 text-[#747b92] dark:text-slate-400 transition duration-300 peer-focus:text-[#5768ea]"
                  aria-hidden="true"
                />
              </div>

              {error && (
                <p
                  role="alert"
                  className="rounded-[10px] border border-red-400/40 bg-red-50 dark:bg-red-950/40 px-3 py-2 text-xs text-red-600 dark:text-red-400"
                >
                  {error}
                </p>
              )}

              <p className="text-xs opacity-75">
                By clicking Sign In you agree to our terms and conditions, privacy policy and reusability rules and
                whatever our CEO says is true.
              </p>

              <button
                type="submit"
                disabled={isLoading}
                aria-busy={isLoading}
                className="mt-3 h-11 rounded-[10px] border-0 bg-[#5768ea] px-5 text-sm font-medium text-[#f9f9f9] transition-colors hover:bg-[#6577ff] disabled:cursor-wait disabled:opacity-70"
              >
                {isLoading ? 'Signing In…' : 'Sign In'}
              </button>
            </form>
            {/* Sign-up form (design parity; not wired to a backend) */}
            <form onSubmit={handleSignup} className="flex h-[400px] w-full flex-col justify-center gap-2 px-6 pb-6 md:p-6">
              <p className="text-xs">
                Already have an account?{' '}
                <button type="button" onClick={() => selectView('signin')} className="text-[#6577ff]">
                  Sign In
                </button>
                .
              </p>
              <label htmlFor="signup-username" className="text-[13px] text-[#747b92] dark:text-slate-400">
                {' '}
                Username{' '}
              </label>
              <div className="relative">
                <input
                  id="signup-username"
                  name="username"
                  type="text"
                  autoComplete="off"
                  placeholder="myusername"
                  className="peer h-11 w-full rounded-[10px] border-0 bg-[#f2f3fd] dark:bg-slate-800 px-3 focus:outline-2 focus:outline-[#6577ff] placeholder:text-[#bdbcd2]"
                />
                <User
                  className="absolute right-3 top-1/2 h-5 w-5 -translate-y-1/2 text-[#747b92] dark:text-slate-400 transition duration-300 peer-focus:text-[#5768ea]"
                  aria-hidden="true"
                />
              </div>
              <label htmlFor="signup-email" className="text-[13px] text-[#747b92] dark:text-slate-400">
                {' '}
                Email{' '}
              </label>
              <div className="relative">
                <input
                  id="signup-email"
                  name="email"
                  type="email"
                  autoComplete="off"
                  placeholder="youremail@gmail.com"
                  className="peer h-11 w-full rounded-[10px] border-0 bg-[#f2f3fd] dark:bg-slate-800 px-3 focus:outline-2 focus:outline-[#6577ff] placeholder:text-[#bdbcd2]"
                />
                <Mail
                  className="absolute right-3 top-1/2 h-5 w-5 -translate-y-1/2 text-[#747b92] dark:text-slate-400 transition duration-300 peer-focus:text-[#5768ea]"
                  aria-hidden="true"
                />
              </div>
              <label htmlFor="signup-password" className="text-[13px] text-[#747b92] dark:text-slate-400">
                {' '}
                Password{' '}
              </label>
              <div className="relative">
                <input
                  id="signup-password"
                  name="password"
                  type="password"
                  placeholder="●●●●●●●●●●●●●●●"
                  className="peer h-11 w-full rounded-[10px] border-0 bg-[#f2f3fd] dark:bg-slate-800 px-3 focus:outline-2 focus:outline-[#6577ff] placeholder:text-[#bdbcd2]"
                />
                <Lock
                  className="absolute right-3 top-1/2 h-5 w-5 -translate-y-1/2 text-[#747b92] dark:text-slate-400 transition duration-300 peer-focus:text-[#5768ea]"
                  aria-hidden="true"
                />
              </div>
              <button
                type="submit"
                className="mt-3 h-11 rounded-[10px] border-0 bg-[#5768ea] px-5 text-sm font-medium text-[#f9f9f9] transition-colors hover:bg-[#6577ff]"
              >
                Sign Up
              </button>
            </form>
          </div>
        </div>
      </div>
    </div>
  );
}