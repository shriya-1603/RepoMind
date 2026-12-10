import { apiFetch, API_BASE_URL } from './api';

export interface User {
  id: number;
  username: string;
  name: string;
  bio: string;
  location: string;
  website: string;
  avatar_url: string | null;
  created_at: string;
  email?: string;
  tutorial_completed?: boolean;
  active_repo?: ActiveRepoState | null;
}

export interface ActiveRepoState {
  analysis_id: string | null;
  repo_url: string | null;
  repo_name: string | null;
  source: 'neo4j' | 'mock' | 'none';
}

export interface AuthResponse {
  token: string;
  user: User;
}

export interface ProfileRepository {
  id: number;
  name: string;
  url: string;
  analysis_id: string | null;
  repo_id: string | null;
  language: string | null;
  file_count: number | null;
  created_at: string;
  analysis_count: number;
}

export interface ActivityItem {
  kind: 'joined' | 'analyzed' | 'imported' | 'profile' | string;
  message: string;
  ref: string | null;
  created_at: string;
}

export interface ProfileResponse {
  user: User;
  is_self: boolean;
  repositories: ProfileRepository[];
  activity: ActivityItem[];
  calendar: Record<string, number>;
  stats: { repositories: number; analyses: number };
}

export interface ProfileUpdate {
  name?: string;
  bio?: string;
  location?: string;
  website?: string;
}

export const signup = (body: { username: string; email: string; password: string; name?: string }) =>
  apiFetch<AuthResponse>('/auth/signup', { method: 'POST', body: JSON.stringify(body) });

export const login = (body: { email: string; password: string }) =>
  apiFetch<AuthResponse>('/auth/login', { method: 'POST', body: JSON.stringify(body) });

export const fetchMe = () => apiFetch<User>('/auth/me');

export const fetchProfile = (username: string) =>
  apiFetch<ProfileResponse>(`/users/${encodeURIComponent(username)}`);

export const updateProfile = (body: ProfileUpdate) =>
  apiFetch<User>('/users/me', { method: 'PATCH', body: JSON.stringify(body) });

export const uploadAvatar = (dataUrl: string) =>
  apiFetch<User>('/users/me/avatar', { method: 'PUT', body: JSON.stringify({ data_url: dataUrl }) });

export const saveActiveRepo = (state: ActiveRepoState) =>
  apiFetch<User>('/users/me/active-repo', { method: 'PUT', body: JSON.stringify(state) });

export const setTutorialCompleted = (completed: boolean) =>
  apiFetch<User>('/users/me/tutorial', { method: 'PUT', body: JSON.stringify({ completed }) });

export const removeAvatar = () => apiFetch<User>('/users/me/avatar', { method: 'DELETE' });

export const resolveAvatarUrl = (url: string | null) => (url ? `${API_BASE_URL}${url}` : null);
