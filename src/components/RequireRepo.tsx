import React from 'react';
import { Link } from 'react-router-dom';
import { FolderGit2 } from 'lucide-react';
import { useRepo } from '../contexts/RepoContext';

interface RequireRepoProps {
  feature: string;
  description: string;
  children: React.ReactNode;
}

/** Shows an empty state instead of demo data until the user has analyzed a repository. */
const RequireRepo: React.FC<RequireRepoProps> = ({ feature, description, children }) => {
  const { analysisId } = useRepo();
  if (analysisId) return <>{children}</>;

  return (
    <div className="h-full flex items-center justify-center px-6 py-20" data-testid="empty-repo-state">
      <div className="max-w-md text-center">
        <div className="mx-auto w-14 h-14 rounded-2xl flex items-center justify-center border border-white/10 bg-white/[0.04] mb-6">
          <FolderGit2 size={24} style={{ color: '#7DA3FF' }} />
        </div>
        <h1 className="text-xl font-semibold text-white">{feature} needs a repository</h1>
        <p className="text-sm mt-3 leading-relaxed" style={{ color: '#8E95A9' }}>{description}</p>
        <p className="text-sm mt-2" style={{ color: '#8E95A9' }}>
          You haven't analyzed a repository yet. Add your first one to get started.
        </p>
        <Link
          to="/dashboard"
          className="inline-flex items-center gap-2 mt-8 px-5 py-2.5 rounded-full text-sm font-medium hover:brightness-110 transition"
          style={{ background: '#5B8CFF', color: '#04050A' }}
        >
          Analyze a repository →
        </Link>
      </div>
    </div>
  );
};

export default RequireRepo;
