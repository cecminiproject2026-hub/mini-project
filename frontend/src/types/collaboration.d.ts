export type ProjectRole = 'owner' | 'advisor' | 'student' | 'viewer';
export type CommentTarget = 'claim' | 'paper' | 'dataset' | 'recommendation';
export type ApprovalTarget = 'project' | CommentTarget;
export type ApprovalDecision = 'submitted' | 'approved' | 'rejected';

export interface AuthUser {
  id: number;
  email: string;
  display_name: string;
}

export interface ProjectMember {
  membership_id: number;
  user_id: number;
  email: string;
  display_name: string;
  role: ProjectRole;
  created_at: string;
}

export interface ProjectComment {
  id: number;
  target_type: CommentTarget;
  target_key: string;
  body: string;
  author_id: number;
  author_name: string;
  resolved: boolean;
  resolved_by: number | null;
  resolved_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ProjectApproval {
  id: number;
  target_type: ApprovalTarget;
  target_key: string;
  decision: ApprovalDecision;
  reason: string;
  actor_id: number;
  actor_name: string;
  created_at: string;
}

export interface ProjectActivity {
  id: number;
  actor_id: number | null;
  actor_name: string | null;
  action: string;
  target_type: string | null;
  target_key: string | null;
  details: Record<string, unknown>;
  created_at: string;
}

export interface CollaborationResponse {
  members: ProjectMember[];
  invites: Array<{
    id: number;
    email: string;
    role: Exclude<ProjectRole, 'owner'>;
    expires_at: string;
    created_at: string;
  }>;
  sharing_enabled: boolean;
  current_role: ProjectRole;
}
