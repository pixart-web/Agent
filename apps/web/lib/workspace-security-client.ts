import { apiError } from './api-messages';
import { authFetch } from './auth-client';

export type ComplianceStatus =
  'not_required' | 'compliant' | 'grace' | 'blocked';

export type MemberSecurityStatus = {
  member_id: string;
  user_id: string;
  email: string;
  full_name: string;
  role: string;
  mfa_enabled: boolean;
  status: ComplianceStatus;
  deadline: string | null;
};

export type WorkspaceSecurity = {
  workspace_id: string;
  workspace_name: string;
  mfa_required: boolean;
  mfa_grace_days: number;
  mfa_required_since: string | null;
  my_status: ComplianceStatus;
  my_deadline: string | null;
  can_manage: boolean;
  compliant_members: number;
  total_members: number;
  members: MemberSecurityStatus[] | null;
};

export type SecurityEvent = {
  id: string;
  event_type: string;
  actor_email: string | null;
  target_email: string | null;
  details: Record<string, unknown>;
  created_at: string;
};

async function json<T>(response: Response): Promise<T> {
  if (!response.ok)
    throw await apiError(
      response,
      `O pedido de segurança do workspace falhou (${response.status}).`,
    );
  return (await response.json()) as T;
}

export function getWorkspaceSecurity(): Promise<WorkspaceSecurity> {
  return authFetch('/api/v1/workspaces/security/status').then((response) =>
    json<WorkspaceSecurity>(response),
  );
}

export function updateWorkspaceSecurity(value: {
  mfa_required: boolean;
  mfa_grace_days: number;
}): Promise<WorkspaceSecurity> {
  return authFetch('/api/v1/workspaces/security/policy', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(value),
  }).then((response) => json<WorkspaceSecurity>(response));
}

export function listSecurityEvents(): Promise<SecurityEvent[]> {
  return authFetch('/api/v1/workspaces/security/events').then((response) =>
    json<SecurityEvent[]>(response),
  );
}

export async function resetMemberMfa(
  workspaceId: string,
  memberId: string,
): Promise<void> {
  const response = await authFetch(
    `/api/v1/workspaces/${workspaceId}/members/${memberId}/mfa-reset`,
    { method: 'POST' },
  );
  if (!response.ok)
    throw await apiError(
      response,
      `Não foi possível repor a verificação (${response.status}).`,
    );
}

export const SECURITY_EVENT_LABELS: Record<string, string> = {
  'workspace.mfa_policy_changed': 'Política de verificação alterada',
  'workspace.member_mfa_reset': 'Verificação de um membro reposta',
  'auth.mfa_enabled': 'Verificação em dois passos ativada',
  'auth.mfa_disabled': 'Verificação em dois passos desativada',
  'auth.mfa_recovery_codes_regenerated': 'Novos códigos de recuperação',
  'auth.mfa_recovery_code_used': 'Código de recuperação usado',
  'auth.mfa_reset_by_platform_admin': 'Verificação reposta pela administração',
};
