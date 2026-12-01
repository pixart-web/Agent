import { apiError } from './api-messages';
import { authFetch } from './auth-client';

export type Brand = {
  id: string;
  client_id: string | null;
  name: string;
  description: string;
  industry: string;
  tone_of_voice: string;
  target_audience: string;
  products_services: string;
  business_goals: string;
  guidelines: string;
  words_to_avoid: string;
  default_hashtags: string[];
  colors: string[];
  fonts: string[];
  logo_url: string;
  website: string;
  language: 'pt-PT' | 'en';
  status: 'active' | 'archived';
  created_at: string;
  updated_at: string;
};

export type BrandInput = Partial<
  Omit<Brand, 'id' | 'created_at' | 'updated_at' | 'status'>
> & { name: string };

export type BrandAsset = {
  id: string;
  brand_id: string;
  name: string;
  kind: string;
  locator: string;
  notes: string;
};

export type SocialAccount = {
  id: string;
  brand_id: string;
  platform: 'facebook' | 'instagram';
  provider: 'simulation' | 'meta';
  display_name: string;
  external_id: string;
  status: 'connected' | 'disconnected' | 'error';
  last_error: string | null;
};

export type BrandDetail = Brand & {
  assets: BrandAsset[];
  social_accounts: SocialAccount[];
  content_count: number;
  campaign_count: number;
};

export type StudioContent = {
  id: string;
  campaign_id: string;
  brand_id: string | null;
  format: string;
  channel: string;
  title: string;
  body: string;
  hashtags: string[];
  call_to_action: string;
  slides: string[];
  media_brief: string;
  variant_group: string | null;
  variant_label: string | null;
  lifecycle_status: string;
  scheduled_for: string | null;
  created_at: string;
};

export type Job = {
  id: string;
  brand_id: string | null;
  kind: 'content_generation' | 'recommendations' | 'report';
  status: 'queued' | 'running' | 'completed' | 'failed';
  result: Record<string, unknown> | null;
  error: string | null;
  created_at: string;
  completed_at: string | null;
};

export type SocialPost = {
  id: string;
  content_id: string;
  social_account_id: string;
  status:
    | 'pending_approval'
    | 'approved'
    | 'publishing'
    | 'published'
    | 'failed'
    | 'rejected'
    | 'cancelled';
  scheduled_for: string;
  attempts: number;
  permalink: string | null;
  error_message: string | null;
  published_at: string | null;
  content_title: string;
  platform: string;
  account_name: string;
  provider: string;
};

export type AdCampaign = {
  id: string;
  brand_id: string;
  name: string;
  objective: string;
  status:
    | 'draft'
    | 'pending_approval'
    | 'approved'
    | 'active'
    | 'paused'
    | 'completed'
    | 'rejected';
  provider: string;
  currency: string;
  daily_budget: string;
  total_budget: string;
  audience: {
    locations?: string[];
    age_min?: number;
    age_max?: number;
    interests?: string[];
  };
  creatives: { headline: string; primary_text: string }[];
  rationale: string;
  spend: string;
  decision_note: string | null;
  approved_at: string | null;
};

export type Totals = {
  reach: number;
  impressions: number;
  engagement: number;
  clicks: number;
  conversions: number;
  spend: number;
  engagement_rate: number | null;
  ctr: number | null;
  cpc: number | null;
  cpm: number | null;
  cost_per_conversion: number | null;
};

export type Performance = {
  period_start: string;
  period_end: string;
  totals: Totals;
  campaigns: {
    campaign_id: string;
    name: string;
    kind: 'organic' | 'paid';
    totals: Totals;
  }[];
  top_content: {
    content_id: string;
    title: string;
    channel: string;
    format: string;
    totals: Totals;
  }[];
  published_posts: number;
  failed_posts: number;
  active_ads: number;
  simulated: boolean;
};

export type AutopilotStatus = {
  meta_integration_enabled: boolean;
  providers: string[];
  image_generation: boolean;
};

const BASE = '/api/v1/autopilot';

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await authFetch(BASE + path, {
    ...init,
    headers: init?.body
      ? { 'Content-Type': 'application/json', ...(init.headers || {}) }
      : init?.headers,
  });
  if (!response.ok)
    throw await apiError(
      response,
      `O pedido ao Marketing Autopilot falhou (${response.status}).`,
    );
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

const post = <T>(path: string, body: unknown) =>
  call<T>(path, { method: 'POST', body: JSON.stringify(body) });

export const autopilot = {
  status: () => call<AutopilotStatus>('/status'),
  brands: () => call<Brand[]>('/brands'),
  brand: (id: string) => call<BrandDetail>(`/brands/${id}`),
  createBrand: (value: BrandInput) => post<Brand>('/brands', value),
  updateBrand: (id: string, value: Partial<BrandInput>) =>
    call<Brand>(`/brands/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(value),
    }),
  addAsset: (
    id: string,
    value: { name: string; kind: string; locator: string },
  ) => post<BrandAsset>(`/brands/${id}/assets`, value),
  generate: (value: {
    brand_id: string;
    brief: string;
    mode: 'posts' | 'editorial_calendar';
    channels: string[];
    formats: string[];
    variants: number;
    pieces: number;
    days?: number;
  }) => post<Job>('/studio/generate', value),
  content: (brandId?: string, status?: string) => {
    const query = new URLSearchParams();
    if (brandId) query.set('brand_id', brandId);
    if (status) query.set('status', status);
    return call<StudioContent[]>(`/studio/content?${query}`);
  },
  approve: (ids: string[], decision: 'approve' | 'return_to_draft') =>
    post<{ approved: string[]; returned: string[]; skipped: object }>(
      '/studio/approvals',
      { content_ids: ids, decision },
    ),
  jobs: () => call<Job[]>('/jobs'),
  job: (id: string) => call<Job>(`/jobs/${id}`),
  accounts: (brandId?: string) =>
    call<SocialAccount[]>(
      `/social/accounts${brandId ? `?brand_id=${brandId}` : ''}`,
    ),
  connect: (value: {
    brand_id: string;
    platform: string;
    display_name: string;
    external_id: string;
    provider: string;
    access_token?: string;
  }) => post<SocialAccount>('/social/accounts', value),
  disconnect: (id: string) =>
    post<SocialAccount>(`/social/accounts/${id}/disconnect`, {}),
  posts: (status?: string) =>
    call<SocialPost[]>(`/social/posts${status ? `?status=${status}` : ''}`),
  schedule: (value: {
    content_id: string;
    social_account_ids: string[];
    scheduled_for: string;
    media_urls: string[];
  }) => post<SocialPost[]>('/social/posts', value),
  decidePosts: (
    ids: string[],
    decision: 'approve' | 'reject' | 'cancel' | 'retry',
  ) =>
    post<{ changed: string[]; skipped: object }>('/social/posts/decisions', {
      post_ids: ids,
      decision,
    }),
  ads: () => call<AdCampaign[]>('/ads'),
  createAd: (value: Record<string, unknown>) => post<AdCampaign>('/ads', value),
  decideAd: (id: string, action: string, note?: string) =>
    post<AdCampaign>(`/ads/${id}/decision`, { action, note }),
  changeBudget: (id: string, daily_budget: string, note: string) =>
    post<AdCampaign>(`/ads/${id}/budget`, { daily_budget, note }),
  performance: (brandId?: string) =>
    call<Performance>(`/performance${brandId ? `?brand_id=${brandId}` : ''}`),
  recommendations: (brandId: string) =>
    post<Job>('/performance/recommendations', { brand_id: brandId }),
  report: (brandId: string) => post<Job>('/reports', { brand_id: brandId }),
};

export const POST_STATUS: Record<SocialPost['status'], string> = {
  pending_approval: 'À espera de aprovação',
  approved: 'Aprovada, agendada',
  publishing: 'A publicar',
  published: 'Publicada',
  failed: 'Falhou',
  rejected: 'Rejeitada',
  cancelled: 'Cancelada',
};

export const AD_STATUS: Record<AdCampaign['status'], string> = {
  draft: 'Rascunho',
  pending_approval: 'À espera de aprovação',
  approved: 'Aprovada (em pausa)',
  active: 'Ativa',
  paused: 'Em pausa',
  completed: 'Concluída',
  rejected: 'Rejeitada',
};

export const OBJECTIVES: Record<string, string> = {
  awareness: 'Notoriedade',
  traffic: 'Tráfego',
  engagement: 'Interação',
  leads: 'Contactos (leads)',
  sales: 'Vendas',
  app_promotion: 'Promoção de app',
};

export const FORMATS: Record<string, string> = {
  post: 'Publicação',
  carousel: 'Carrossel',
  story: 'Story',
  reel: 'Reel',
  video: 'Vídeo',
  ad: 'Anúncio',
  article: 'Artigo',
  email: 'Email',
};

export const CHANNELS: Record<string, string> = {
  instagram: 'Instagram',
  facebook: 'Facebook',
  linkedin: 'LinkedIn',
  tiktok: 'TikTok',
  x: 'X',
  blog: 'Blog',
  email: 'Email',
};
