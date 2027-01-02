import NextAuth from 'next-auth';
import Credentials from 'next-auth/providers/credentials';

const BACKEND_API_URL = (
  process.env.AUTH_BACKEND_URL ??
  process.env.NEXT_PUBLIC_API_URL ??
  'http://localhost:8000'
).replace(/\/+$/, '');

interface BackendLoginResponse {
  token: string;
  expires_at: string;
  user: {
    id: string;
    tenant_id: string;
    email: string;
    name: string;
    role: string;
  };
}

export const { handlers, signIn, signOut, auth } = NextAuth({
  providers: [
    Credentials({
      credentials: {
        email: { type: 'email', label: 'Email' },
        password: { type: 'password', label: 'Password' },
      },
      async authorize(credentials) {
        const email = credentials?.email;
        const password = credentials?.password;
        if (typeof email !== 'string' || typeof password !== 'string') {
          return null;
        }
        const trimmedEmail = email.trim().toLowerCase();
        if (!trimmedEmail || !password) {
          return null;
        }

        try {
          const res = await fetch(`${BACKEND_API_URL}/api/auth/login`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              email: trimmedEmail,
              password,
              device_label: 'nextjs-web',
            }),
            cache: 'no-store',
          });
          if (!res.ok) {
            return null;
          }
          const data = (await res.json()) as BackendLoginResponse;
          if (!data?.token || !data?.user?.id) {
            return null;
          }
          return {
            id: data.user.id,
            name: data.user.name,
            email: data.user.email,
            role: data.user.role,
            tenantId: data.user.tenant_id,
            accessToken: data.token,
          };
        } catch {
          return null;
        }
      },
    }),
  ],
  session: {
    strategy: 'jwt',
    maxAge: 12 * 60 * 60, // 12 hours, aligned with backend session TTL
  },
  callbacks: {
    async jwt({ token, user }) {
      if (user) {
        const ext = user as typeof user & {
          role?: string;
          tenantId?: string;
          accessToken?: string;
        };
        token.role = ext.role;
        token.tenantId = ext.tenantId;
        token.accessToken = ext.accessToken;
      }
      return token;
    },
    async session({ session, token }) {
      const extSession = session as typeof session & {
        accessToken?: string;
        user: typeof session.user & { role?: string; tenantId?: string };
      };
      extSession.accessToken = typeof token.accessToken === 'string' ? token.accessToken : undefined;
      if (extSession.user) {
        extSession.user.role = typeof token.role === 'string' ? token.role : undefined;
        extSession.user.tenantId = typeof token.tenantId === 'string' ? token.tenantId : undefined;
      }
      return extSession;
    },
  },
  events: {
    async signOut(message) {
      if ('token' in message && message.token && typeof message.token.accessToken === 'string') {
        try {
          await fetch(`${BACKEND_API_URL}/api/auth/logout`, {
            method: 'POST',
            headers: { Authorization: `Bearer ${message.token.accessToken}` },
          });
        } catch {
          // Best-effort revocation; backend sessions also expire server-side.
        }
      }
    },
  },
  pages: {
    signIn: '/login',
  },
});
