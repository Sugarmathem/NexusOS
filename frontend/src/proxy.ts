import { NextResponse } from 'next/server';
import { auth } from '@/lib/auth';

/**
 * Route protection (Next.js 16 proxy convention — middleware.ts is deprecated).
 * Protects /fleet, /inventory, /logs, /trucks/[id], /ai-insights.
 * Public: / and /login.
 */
export default auth((request) => {
  const isProtected =
    request.nextUrl.pathname.startsWith('/fleet') ||
    request.nextUrl.pathname.startsWith('/inventory') ||
    request.nextUrl.pathname.startsWith('/logs') ||
    request.nextUrl.pathname.startsWith('/trucks') ||
    request.nextUrl.pathname.startsWith('/ai-insights');

  if (!isProtected || request.auth) {
    return NextResponse.next();
  }

  const loginUrl = new URL('/login', request.nextUrl.origin);
  return NextResponse.redirect(loginUrl);
});

export const config = {
  matcher: [
    '/fleet/:path*',
    '/inventory/:path*',
    '/logs/:path*',
    '/trucks/:path*',
    '/ai-insights/:path*',
  ],
};