import React, { useState } from 'react';
import { resolveAvatarUrl } from '../services/authApi';

interface UserAvatarProps {
  username: string;
  name?: string;
  avatarUrl: string | null;
  size?: number;
  className?: string;
}

// Deterministic hue per username so default avatars stay stable.
const hueFor = (s: string) => {
  let h = 0;
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0;
  return h % 360;
};

const initialsFor = (name: string, username: string) => {
  const source = name.trim() || username;
  const parts = source.split(/[\s_-]+/).filter(Boolean);
  const letters = parts.length > 1 ? parts[0][0] + parts[1][0] : source.slice(0, 2);
  return letters.toUpperCase();
};

const UserAvatar: React.FC<UserAvatarProps> = ({ username, name = '', avatarUrl, size = 32, className = '' }) => {
  const [failed, setFailed] = useState(false);
  const src = resolveAvatarUrl(avatarUrl);
  const style: React.CSSProperties = { width: size, height: size, minWidth: size };

  if (src && !failed) {
    return (
      <img
        src={src}
        alt={`@${username}`}
        onError={() => setFailed(true)}
        className={`rounded-full object-cover border border-white/10 ${className}`}
        style={style}
      />
    );
  }

  const hue = hueFor(username);
  return (
    <div
      role="img"
      aria-label={`@${username}`}
      className={`rounded-full flex items-center justify-center font-semibold text-white select-none border border-white/10 ${className}`}
      style={{
        ...style,
        fontSize: Math.max(10, size * 0.36),
        background: `linear-gradient(135deg, hsl(${hue} 70% 55%), hsl(${(hue + 50) % 360} 70% 38%))`,
      }}
    >
      {initialsFor(name, username)}
    </div>
  );
};

export default UserAvatar;
