import { createContext, useContext } from 'react';

export interface User {
  username: string;
  role: string;
  display_name: string;
  permissions: string[];
}
export interface AuthState {
  user: User | null;
  token: string | null;
  isAuthenticated: boolean;
  mustChangePassword?: boolean;
  mfaEnrollmentRequired?: boolean; // the administrator requires two-factor and this account has none yet
}
export interface AuthContextType extends AuthState {
  login: (username: string, password: string, otp?: string, fund?: string) => Promise<void>;
  mfaEnrolled: () => void;
  logout: () => Promise<void>;
  changePassword: (currentPassword: string, newPassword: string) => Promise<void>;
  hasPermission: (permission: string) => boolean;
}
export const AuthContext = createContext<AuthContextType | null>(null);
export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
}
