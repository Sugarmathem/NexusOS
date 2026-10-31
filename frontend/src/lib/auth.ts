import NextAuth from 'next-auth';
import Credentials from 'next-auth/providers/credentials';
import bcrypt from 'bcryptjs';

// MVP: single hardcoded operator account. Replace with a database adapter later.
const ADMIN_EMAIL = 'REDACTED_LEGACY_EMAIL';
const ADMIN_PASSWORD_HASH = bcrypt.hashSync('REDACTED_LEGACY_PASSWORD', 10);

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
        if (email.trim().toLowerCase() !== ADMIN_EMAIL) {
          return null;
        }

        const isValid = await bcrypt.compare(password, ADMIN_PASSWORD_HASH);
        if (!isValid) {
          return null;
        }

        return { id: '1', name: 'NexusOS Admin', email: ADMIN_EMAIL };
      },
    }),
  ],
  session: {
    strategy: 'jwt',
  },
  pages: {
    signIn: '/login',
  },
});