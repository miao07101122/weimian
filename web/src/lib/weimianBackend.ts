/**
 * 未眠服务器适配层。
 *
 * 前端只调用同源 `/api/*`：
 * 登录态、模型密钥、Notion/MiniMax/MCP 等凭据全部留在未眠服务器。
 */
import { localCompanionAvatar, saveCompanionAvatarFile } from '../shell/localStore';

export type WeimianAuth = {
  authenticated: boolean;
  username: string;
  csrf_token: string;
  expires_at: number;
};

export type WeimianConversation = {
  id: string;
  title: string;
  preview?: string | null;
  created_at: number;
  updated_at: number;
};

export type WeimianMessage = {
  id: string;
  role: 'user' | 'assistant' | 'tool' | 'system';
  content: string;
  content_type?: string;
  status: 'pending' | 'streaming' | 'complete' | 'failed' | 'cancelled';
  error?: string | null;
  quoted_text?: string | null;
  reasoning_content?: string | null;
  reasoning_details?: unknown[];
  inner_voice?: string | null;
  // 伴侣留言的投递方式（metadata_json.delivery）；'silence_greeting' = 失联保底问候
  delivery?: string | null;
  tool_runs?: WeimianToolRun[];
  created_at: number;
  updated_at: number;
};

export type WeimianToolRun = {
  id: string;
  round_index: number;
  tool_name: string;
  arguments: Record<string, unknown>;
  result?: unknown;
  status: string;
  error?: string | null;
};

export type WeimianConversationDetail = WeimianConversation & {
  messages: WeimianMessage[];
  has_more?: boolean;
  next_before?: string | null;
};

export type WeimianCompanionProfile = {
  name: string;
  persona: string;
  avatar_url?: string | null;
  /** 用户自己的称呼，空字符串表示没设置。 */
  user_name?: string;
};
/** 首页留言签：手机服务里当前的一句话；没有或连不上时为 null。 */
export type WeimianNoteCard = { text: string; author: 'companion' | 'user'; at: number };
/** 情侣空间"TA的动态"：伴侣现在的状态 + 最近做过的事（自由活动 / 看过你 / 写给你）。 */
export type WeimianFeedItem = { kind: 'activity' | 'look' | 'wrote'; at: number; text: string; detail: string; ref: string };
export type WeimianCompanionFeed = {
  now: number;
  status: { state: 'running' | 'waiting' | 'paused' | 'off'; running_since: number | null; running_thought: string; last_wake_at: number | null; next_wake_at: number | null; paused_until: number | null; next_intention: string };
  today: { activity: number; look: number; wrote: number };
  items: WeimianFeedItem[];
};
export type CollaborationTarget = 'companion' | 'codex' | 'both';
export type CollaborationMessage = { id: string; author: 'user' | 'companion' | 'codex'; target: CollaborationTarget; content: string; status: string; metadata: Record<string, unknown>; created_at: number; updated_at: number };
export type CollaborationMemoryEntry = { id: string; content: string; source: 'user' | 'companion' | 'codex'; status: 'candidate' | 'confirmed' | 'rejected'; created_at: number; updated_at: number };
export type CollaborationRoom = { id: string; title: string; messages: CollaborationMessage[]; memory_entries: CollaborationMemoryEntry[]; participants: { id: string; name: string; online: boolean }[] };
export type GroupChatSyncMessage = { id: string | number; group_id: string; group_name?: string; sender_id?: string; sender_name?: string; role?: string; type?: string; content: string; metadata?: Record<string, unknown>; timestamp: number };
export type WeimianSticker = { id: string; name: string; url: string; description?: string; category?: string };
export type WeimianStickerList = { items: WeimianSticker[]; categories?: string[] };
export type WeimianQuoteMessage = { id: string; deleted?: boolean; conversation_id?: string; role?: 'user' | 'assistant'; content?: string; content_type?: string; created_at?: number };
export type WeimianQuote = { id: string; title: string; created_at: number; count: number; date: string | null; conversation_id: string | null; messages?: WeimianQuoteMessage[]; names?: { companion: string; user: string } };
export type WeimianAttachment = { id: string; name: string; media_type: string; size: number; sha256: string; url: string };
export type WeimianCoupleItem = {id:string;kind:'moment'|'comment'|'anniversary'|'mood'|'letter'|'whisper'|'wish';title:string;content:string;actor:'user'|'companion';parent_id?:string|null;event_date?:string|null;metadata:Record<string,unknown>;created_at:number;updated_at:number};
export type WeimianCountdown = {id:string;title:string;date:string;repeat:'none'|'yearly'|'monthly';note:string;relationship_start:boolean;added_by:'user'|'companion';next_date:string|null;days_until:number|null;days_since:number|null;nth:number|null};
export type WeimianCountdownInput = {title?:string;date?:string;repeat?:'none'|'yearly'|'monthly';note?:string};
/** 健康 · 手环：手机服务存的每天最后一次上报（最多 35 天）。数字缺了就是 null。 */
export type WeimianBandSleep = { start: number | null; end: number | null; minutes: number | null; stages: Record<string, number> };
export type WeimianBandExercise = { name: string; start: number; end: number; minutes: number };
export type WeimianBandSnapshot = {
  generated_at: number | null; received_at: number | null; has_data: boolean; steps: number | null;
  heart_rate: { latest: number | null; latest_at: number | null; avg: number | null; min: number | null; max: number | null };
  spo2: { latest: number | null; latest_at: number | null };
  sleep: WeimianBandSleep | null; exercises: WeimianBandExercise[];
};
export type WeimianBandDay = WeimianBandSnapshot & { day: string };
export type WeimianBand =
  | { available: false }
  | {
      available: true;
      status: { reported: boolean; available: boolean; permission_ready: boolean; error: string; received_at: number | null; missing_permissions: string[] };
      today: string; last_data_day: string | null; stale_days: number; never_synced: boolean;
      latest: WeimianBandSnapshot | null; days: WeimianBandDay[];
    };
/** 健康 · 经期：标过"这天是经期"的日子（YYYY-MM-DD，从早到晚）。today 是服务器的北京时间今天。 */
export type WeimianPeriodDays = { today: string; days: string[] };
export type WeimianDayRange = { start: string; end?: string };
export type WeimianLedgerAccount = {id:string;name:string;kind:string;balance:number;note:string;credit_limit?:number|null;used_limit?:number|null;statement_day?:number|null;repayment_day?:number|null;include_in_net_assets:number;hidden:number;archived:number;favorite:number;sort_order:number};
export type WeimianLedgerCategory = {id:string;name:string;kind:'expense'|'income';parent_id?:string|null;icon?:string;sort_order:number};
export type WeimianLedgerEntry = {id:string;kind:'expense'|'income'|'transfer';amount:number;original_amount?:number|null;discount_amount?:number;fee_amount:number;category_id?:string|null;category_name?:string|null;parent_category_name?:string|null;account_id?:string|null;account_name?:string|null;from_account_id?:string|null;to_account_id?:string|null;from_account_name?:string|null;to_account_name?:string|null;note:string;entry_date:string;actor:'user'|'companion';created_at:number};
export type WeimianLedgerBudget={id:string;period:string;category_id?:string|null;category_name?:string|null;amount:number;spent?:number;remaining?:number};
export type WeimianSavingsGoal={id:string;name:string;target_amount:number;saved_amount:number;target_date?:string|null;note:string;completed:number};
export type WeimianShoppingItem={id:string;name:string;estimated_amount:number;quantity:number;note:string;purchased:number;created_by:'user'|'companion'};
export type WeimianLedgerTemplate={id:string;name:string;kind:'expense'|'income';category_id?:string|null;account_id?:string|null;category_name?:string|null;account_name?:string|null;note:string;amount?:number|null;include_amount:number;sort_order:number};
export type WeimianLedgerInstallmentItem={id:string;plan_id:string;installment_number:number;due_date:string;amount:number;status:'scheduled'|'posted';entry_id?:string|null};
export type WeimianLedgerInstallmentPlan={id:string;name:string;kind:'expense'|'income';total_amount:number;installment_count:number;first_due_date:string;account_id:string;category_id?:string|null;category_name?:string|null;account_name?:string|null;note:string;items:WeimianLedgerInstallmentItem[];posted_count:number;posted_amount:number;remaining_count:number;remaining_amount:number};
export type WeimianLedgerSettings={month_start_day:number;week_start_day:0|1;expense_color:string;income_color:string;home_card_fields:{income:'expense'|'income'|'balance';assets:'net'|'total'|'liabilities';budget:'remaining'|'used'|'total'};home_theme_image:string;home_theme_height:number};
export type WeimianLedger = {accounts:WeimianLedgerAccount[];visible_accounts:WeimianLedgerAccount[];selectable_accounts:WeimianLedgerAccount[];categories:WeimianLedgerCategory[];entries:WeimianLedgerEntry[];budgets:WeimianLedgerBudget[];savings_goals:WeimianSavingsGoal[];shopping_items:WeimianShoppingItem[];templates:WeimianLedgerTemplate[];installment_plans:WeimianLedgerInstallmentPlan[];settings:WeimianLedgerSettings;month:{key:string;income:number;expense:number;balance:number;start:string;end:string};week:{start:string;end:string;income:number;expense:number;balance:number};assets:{total:number;liabilities:number;net:number};reports:{expense_by_category:Array<{category_id?:string|null;name:string;parent_category_name?:string|null;amount:number}>;daily:Array<{date:string;income:number;expense:number;total:number}>}};

export type WeimianTreasuryStatus = { account: null | { id:string; name:string; balance:number; target:number; remaining:number; progress:number; hidden:number; archived:number }; today: { date:string; checkin_amount:number|null; task_amount:number; xhs_amount:number; penalty_amount:number; total:number }; recent_events: Array<{event_type:string;event_date:string;amount:number}>; month?: { key:string; income:number; expense:number }; all_time?: { income:number; expense:number }; entries?: Array<{ id:string; kind:'income'|'expense'|'transfer'; amount:number; date:string; note:string; actor:string; category:string }> };

export type WeimianStreamEvent = Record<string, unknown> & { type?: string };
export type WeimianReplyJob = { id:string; status:'pending'|'running'|'succeeded'|'failed'|'cancelled'; conversation_id:string; error?:string|null };

export type WeimianActivity = { id: number; kind: string; summary: string; status: string; actor: 'user' | 'companion' | 'system'; created_at: number };
export type WeimianNotionItem = { id: string; title: string; date: string; url?: string };
export type WeimianNotionPage = WeimianNotionItem & { content?: string };
export type WeimianImportPreview = { batch_id:string; format:string; total_messages:number; characters:Array<{id:string;name:string;messages:number;first_at?:string|null;last_at?:string|null;unsupported_types?:string[]}> };
export type WeimianBackupUpload = { upload_id:string; filename:string; size:number; sha256:string; uploaded_at:number; status:'staged' };
export type WeimianMessageSearchResult = { id: string; conversation_id: string; conversation_title: string; role: 'user' | 'assistant'; snippet: string; created_at: number };
export type WeimianServerSettings = Record<string, any> & { default_model: string; vision_enabled:boolean; vision_model:string; vision_base_url:string; vision_api_key?:string; vision_api_key_configured?:boolean; image_generation_enabled:boolean; image_generation_model:string; image_generation_base_url:string; image_generation_api_key?:string; image_generation_api_key_configured?:boolean; context_rounds: number; tool_rounds: number; response_streaming:boolean; response_message_mode:'single'|'sentences'; response_sticker_mode:'none'|'inline'|'end'; timezone: string; time_awareness_enabled: boolean; weather_location: string; weather_latitude?: number|null; weather_longitude?: number|null; notion_enabled: boolean; notion_database_id: string; notion_notes_database_id: string; xhs_server_url: string; xhs_platform: string; maintenance_web_hosts?: string[]; tools: Array<{name:string;description:string;permission:'auto'|'confirm'|'deny';label?:string;group?:string;group_label?:string;via_group?:string|null;via_group_label?:string|null}> };
export type WeimianMcp = {id:string;name:string;url:string;enabled:boolean;tools:Array<unknown>};
export type WeimianSystemStatus = {service:{ok:boolean;version:string;started_at:number};gateway:{ok:boolean};autonomy:{enabled:boolean;label:string;paused_until?:number;daily?:Record<string,number>;limits?:Record<string,number>};code_execution:{enabled:boolean;label:string};mcp:{connected:number;label:string};jobs:Record<string,number>};

let csrfToken = '';

const refreshCsrfToken = async (): Promise<boolean> => {
  try {
    const response = await fetch('/api/auth/me', { credentials: 'same-origin' });
    if (!response.ok) { csrfToken = ''; return false; }
    const value = await response.json() as WeimianAuth;
    csrfToken = value.csrf_token;
    return Boolean(csrfToken);
  } catch {
    csrfToken = '';
    return false;
  }
};

const errorMessage = async (response: Response): Promise<string> => {
  try {
    const body = await response.json() as { detail?: string; message?: string };
    return body.detail || body.message || `请求失败（${response.status}）`;
  } catch {
    return `请求失败（${response.status}）`;
  }
};

/** 上传表情包专用：代理层（nginx）返回的不是 JSON 时，给一句看得懂的中文。 */
const uploadErrorMessage = async (response: Response): Promise<string> => {
  if (response.status === 413) return '图片太大，服务器没收（最大 2MB）。';
  if (response.status === 502 || response.status === 503 || response.status === 504) return '服务器暂时没连上，等一会儿再试。';
  if (response.status === 401) return '登录已过期，刷新页面重新登录后再传。';
  if (response.status === 403) return '没有通过安全校验，刷新页面后再试一次。';
  return errorMessage(response);
};

/** 接口报错：message 是给人看的那句，status/body 留给需要按情况处理的页面（比如 409 时给的候选）。 */
export class WeimianApiError extends Error {
  status: number;
  body: Record<string, unknown>;
  constructor(message: string, status: number, body: Record<string, unknown>) {
    super(message);
    this.status = status;
    this.body = body;
  }
}

const apiError = async (response: Response): Promise<WeimianApiError> => {
  let body: Record<string, unknown> = {};
  try { const value = await response.json(); if (value && typeof value === 'object') body = value as Record<string, unknown>; } catch { /* 不是 JSON */ }
  const detail = typeof body.detail === 'string' ? body.detail : typeof body.message === 'string' ? body.message : '';
  return new WeimianApiError(detail || `请求失败（${response.status}）`, response.status, body);
};

export const request = async <T>(path: string, options: RequestInit = {}, retried = false): Promise<T> => {
  const method = (options.method || 'GET').toUpperCase();
  const needsCsrf = method !== 'GET' && method !== 'HEAD' && path !== '/api/auth/login';
  if (needsCsrf && !csrfToken) await refreshCsrfToken();
  const headers = new Headers(options.headers);
  if (options.body && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json');
  if (needsCsrf && csrfToken) headers.set('X-CSRF-Token', csrfToken);
  const response = await fetch(path, { ...options, headers, credentials: 'same-origin' });
  if (response.status === 403 && needsCsrf && !retried && await refreshCsrfToken()) {
    return request<T>(path, options, true);
  }
  if (!response.ok) throw await apiError(response);
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
};

const requestBlob = async (path: string, body: Record<string, unknown>): Promise<Blob> => {
  if (!csrfToken) await refreshCsrfToken();
  const response = await fetch(path, { method:'POST', credentials:'same-origin', headers:{'Content-Type':'application/json','X-CSRF-Token':csrfToken}, body:JSON.stringify(body) });
  if (!response.ok) throw new Error(await errorMessage(response));
  return response.blob();
};

export type CodeTaskLimits = {request_timeout:number;task_timeout:number;task_requests:number};
export type CodeTask = {id:string;task:string;status:string;phase:string;error:string;created_at:number;updated_at:number;requests_used:number;max_requests:number;review_status:string;review_requests:number;review:string;can_resume:boolean;result:{content?:string};steps:Array<{seq:number;tool_name:string;path:string;status:string;result:string}>;events:Array<{phase:string;message:string;created_at:number}>};
export type CodeTaskList = {items:CodeTask[];enabled:boolean;limits:CodeTaskLimits;daily_budget:number};
export const WeimianBackend = {
  codeTaskReviews: (conversationId:string,after:number):Promise<{items:WeimianMessage[]}> => request(`/api/code-tasks/reviews?conversation_id=${encodeURIComponent(conversationId)}&after=${after}`),
  codeTasks: ():Promise<CodeTaskList> => request('/api/code-tasks'),
  controlCodeTask: (id:string,action:'cancel'|'resume',acknowledge_unknown=false):Promise<CodeTask> => request(`/api/code-tasks/${encodeURIComponent(id)}/control`,{method:'POST',body:JSON.stringify({action,acknowledge_unknown})}),
  saveCodeTaskLimits: (limits:CodeTaskLimits):Promise<{ok:boolean}> => request('/api/code-tasks/limits',{method:'PUT',body:JSON.stringify(limits)}),
  async auth(): Promise<WeimianAuth | null> {
    try {
      const value = await request<WeimianAuth>('/api/auth/me');
      csrfToken = value.csrf_token;
      return value;
    } catch {
      csrfToken = '';
      return null;
    }
  },

  async login(username: string, password: string): Promise<WeimianAuth | null> {
    await request('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    });
    return this.auth();
  },

  listConversations(includeArchived=false): Promise<{ items: WeimianConversation[] }> {
    return request(`/api/conversations${includeArchived?'?include_archived=true':''}`);
  },

  async companionProfile(): Promise<WeimianCompanionProfile> {
    const profile = await request<WeimianCompanionProfile>('/api/app/companion-profile');
    return { ...profile, avatar_url: await localCompanionAvatar(profile.avatar_url) };
  },
  noteCard(): Promise<{ note: WeimianNoteCard | null }> {
    return request('/api/app/note-card');
  },
  noteHistory(count = 60): Promise<{ note: WeimianNoteCard | null; history: WeimianNoteCard[] }> {
    return request(`/api/app/note-card?history=${count}`);
  },
  writeNoteCard(text: string): Promise<{ note: WeimianNoteCard | null }> {
    return request('/api/app/note-card', { method: 'POST', body: JSON.stringify({ text }) });
  },
  companionFeed(days = 7): Promise<WeimianCompanionFeed> {
    return request(`/api/app/companion-feed?days=${days}`);
  },
  overview(): Promise<{ available: boolean; lines: string[] }> {
    return request('/api/app/overview');
  },
  collaborationRoom(): Promise<CollaborationRoom> { return request('/api/collaboration/room'); },
  sendCollaborationMessage(content: string, target: CollaborationTarget, quotedMessageId?: string | null): Promise<CollaborationMessage> {
    return request('/api/collaboration/room/messages', { method: 'POST', body: JSON.stringify({ content, target, quoted_message_id: quotedMessageId || null }) });
  },
  collaborationSearch(query: string): Promise<{ items: CollaborationMessage[] }> { return request(`/api/collaboration/room/search?q=${encodeURIComponent(query)}`); },
  deleteCollaborationMessage(messageId: string): Promise<{ deleted: string }> { return request(`/api/collaboration/room/messages/${encodeURIComponent(messageId)}`, { method: 'DELETE' }); },
  deleteCollaborationMessages(messageIds: string[]): Promise<{ deleted: number }> { return request('/api/collaboration/room/messages/delete-batch', { method: 'POST', body: JSON.stringify({ message_ids: messageIds }) }); },
  syncGroupChatMessages(messages: GroupChatSyncMessage[]): Promise<{ synced: number }> { return request('/api/group-chat/history/sync', { method: 'POST', body: JSON.stringify({ messages }) }); },
  syncGroupChats(groups: Array<{ id: string; name: string }>): Promise<{ synced: number }> { return request('/api/group-chat/groups/sync', { method: 'POST', body: JSON.stringify({ groups }) }); },
  groupChatOutbox(groupId: string): Promise<{ items: Array<{ id: number; group_id: string; sender_id: string; sender_name: string; content: string; metadata: Record<string, unknown>; created_at: number }> }> { return request(`/api/group-chat/outbox?group_id=${encodeURIComponent(groupId)}`); },
  ackGroupChatOutbox(id: number): Promise<{ acknowledged: number }> { return request(`/api/group-chat/outbox/${id}/ack`, { method: 'POST', body: JSON.stringify({}) }); },
  addCollaborationMemory(content: string, source: 'user' | 'companion' | 'codex' = 'user'): Promise<{ id: string; status: string }> {
    return request('/api/collaboration/room/memory', { method: 'POST', body: JSON.stringify({ content, source }) });
  },
  pendingCollaborationMessages(target: 'companion' | 'codex'): Promise<{ items: CollaborationMessage[] }> { return request(`/api/collaboration/room/pending?target=${target}`); },
  replyCollaborationMessage(messageId: string, author: 'companion' | 'codex', content: string): Promise<CollaborationMessage> {
    return request(`/api/collaboration/room/messages/${encodeURIComponent(messageId)}/reply`, { method: 'POST', body: JSON.stringify({ author, content }) });
  },
  completeCollaborationMessage(messageId: string): Promise<CollaborationMessage> {
    return request(`/api/collaboration/room/messages/${encodeURIComponent(messageId)}/complete`, { method: 'POST', body: JSON.stringify({}) });
  },
  updateCollaborationMemory(id: string, status: 'candidate' | 'confirmed' | 'rejected'): Promise<{ id: string; status: string }> {
    return request(`/api/collaboration/room/memory/${encodeURIComponent(id)}`, { method: 'PATCH', body: JSON.stringify({ status }) });
  },
  quotes(query = ''): Promise<{ items: WeimianQuote[]; names: { companion: string; user: string } }> { return request(`/api/quotes${query ? `?q=${encodeURIComponent(query)}` : ''}`); },
  quote(id: string): Promise<WeimianQuote> { return request(`/api/quotes/${encodeURIComponent(id)}`); },
  deleteQuote(id: string): Promise<void> { return request(`/api/quotes/${encodeURIComponent(id)}`, { method: 'DELETE' }); },
  stickers(): Promise<WeimianStickerList> { return request('/api/app/stickers'); },
  /** 前端关键步骤/异常写进后端日志（只传文字）；失败也不抛，不影响界面。 */
  clientLog(event: string, detail = ''): Promise<void> { return request<unknown>('/api/app/client-log', { method: 'POST', body: JSON.stringify({ event, detail: detail.slice(0, 600), page: (typeof location !== 'undefined' ? location.pathname : '').slice(0, 120) }) }).then(() => undefined, () => undefined); },
  saveStickers(items: WeimianSticker[]): Promise<WeimianStickerList> { return request('/api/app/stickers', { method: 'PUT', body: JSON.stringify(items.map(({ id, name, url, description, category }) => ({ id, name, url, description: description || '', category: category || '' }))) }); },
  async uploadSticker(file: File, name: string, description: string, category?: string): Promise<WeimianStickerList & { item: WeimianSticker }> {
    const form = new FormData(); form.append('file', file); form.append('name', name); form.append('description', description); if (category) form.append('category', category);
    for (let attempt = 0; ; attempt += 1) {
      if (!csrfToken) await refreshCsrfToken();
      const controller = new AbortController(); const timer = setTimeout(() => controller.abort(), 60_000);
      let response: Response;
      try { response = await fetch('/api/app/stickers/upload', { method: 'POST', credentials: 'same-origin', headers: { 'X-CSRF-Token': csrfToken }, body: form, signal: controller.signal }); }
      catch { throw new Error(controller.signal.aborted ? '上传超时了（网络太慢），图片没传上去，再试一次。' : '网络连接失败，图片没传上去，检查网络后再试。'); }
      finally { clearTimeout(timer); }
      if (response.status === 403 && attempt === 0 && await refreshCsrfToken()) continue;
      if (!response.ok) throw new Error(await uploadErrorMessage(response));
      return response.json();
    }
  },
  updateSticker(id: string, patch: { name?: string; description?: string; category?: string }): Promise<WeimianStickerList & { item: WeimianSticker }> { return request(`/api/app/stickers/${encodeURIComponent(id)}`, { method: 'PATCH', body: JSON.stringify(patch) }); },
  deleteSticker(id: string): Promise<WeimianStickerList> { return request(`/api/app/stickers/${encodeURIComponent(id)}`, { method: 'DELETE' }); },
  createStickerCategory(name: string): Promise<WeimianStickerList> { return request('/api/app/stickers/categories', { method: 'POST', body: JSON.stringify({ name }) }); },
  renameStickerCategory(name: string, newName: string): Promise<WeimianStickerList> { return request(`/api/app/stickers/categories/${encodeURIComponent(name)}`, { method: 'PATCH', body: JSON.stringify({ name: newName }) }); },
  deleteStickerCategory(name: string): Promise<WeimianStickerList> { return request(`/api/app/stickers/categories/${encodeURIComponent(name)}`, { method: 'DELETE' }); },
  assignStickers(ids: string[], category: string): Promise<WeimianStickerList & { changed: number }> { return request('/api/app/stickers/categories/assign', { method: 'POST', body: JSON.stringify({ ids, category }) }); },
  autoCategorizeStickers(): Promise<WeimianStickerList & { changed: number; unmatched: number }> { return request('/api/app/stickers/auto-categorize', { method: 'POST' }); },
  async uploadAttachment(file: File): Promise<WeimianAttachment> { if (!csrfToken) await refreshCsrfToken(); const form = new FormData(); form.append('file', file); const response = await fetch('/api/attachments', { method: 'POST', credentials: 'same-origin', headers: { 'X-CSRF-Token': csrfToken }, body: form }); if (!response.ok) throw new Error(await errorMessage(response)); return response.json(); },

  updateCompanionProfile(profile: Pick<WeimianCompanionProfile, 'name' | 'persona' | 'user_name'>): Promise<{ ok: boolean }> {
    return request('/api/app/companion-profile', {
      method: 'PUT',
      body: JSON.stringify(profile),
    });
  },

  async uploadCompanionAvatar(file: File): Promise<{ ok: boolean; avatar_url: string }> {
    if (!csrfToken) await refreshCsrfToken();
    const form = new FormData();
    form.append('avatar', file);
    const response = await fetch('/api/app/companion-avatar', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'X-CSRF-Token': csrfToken },
      body: form,
    });
    if (!response.ok) throw new Error(await errorMessage(response));
    const result = await response.json() as { ok: boolean; avatar_url: string };
    // 换头像时把这张图直接存进本机，之后不用再从服务器拉。
    if (result.avatar_url) await saveCompanionAvatarFile(result.avatar_url, file);
    return result;
  },

  treasuryStatus(): Promise<WeimianTreasuryStatus> { return request('/api/treasury/status'); },

  activities(): Promise<{ items: WeimianActivity[] }> { return request('/api/activities'); },
  notionDiaries(): Promise<{ items: WeimianNotionItem[] }> { return request('/api/notion/diaries'); },
  notionNotes(query: string): Promise<{ items: WeimianNotionItem[] }> { return request(`/api/notion/notes?query=${encodeURIComponent(query)}`); },
  notionPage(id: string): Promise<WeimianNotionPage> { return request(`/api/notion/pages/${encodeURIComponent(id)}`); },
  createNotionDiary(value:{title:string;date:string;content:string}):Promise<{id:string;url?:string;title:string;date:string}>{return request('/api/notion/diaries',{method:'POST',body:JSON.stringify(value)});},
  async previewArcadeImport(file:File):Promise<WeimianImportPreview>{
    if(!csrfToken) await refreshCsrfToken(); const form=new FormData(); form.append('file',file);
    const response=await fetch('/api/imports/arcade/preview',{method:'POST',credentials:'same-origin',headers:{'X-CSRF-Token':csrfToken},body:form});
    if(!response.ok) throw new Error(await errorMessage(response)); return response.json();
  },
  async uploadBackup(file:File):Promise<WeimianBackupUpload>{
    if(!csrfToken) await refreshCsrfToken(); const form=new FormData(); form.append('file',file);
    const response=await fetch('/api/imports/backup/upload',{method:'POST',credentials:'same-origin',headers:{'X-CSRF-Token':csrfToken},body:form});
    if(!response.ok) throw new Error(await errorMessage(response)); return response.json();
  },
  commitArcadeImport(batchId:string,character_ids:string[]):Promise<{conversations:number;messages:number;duplicates:number;special:number}>{return request(`/api/imports/arcade/${encodeURIComponent(batchId)}/commit`,{method:'POST',body:JSON.stringify({character_ids})});},
  searchMessages(query: string, role = ''): Promise<{ items: WeimianMessageSearchResult[] }> {
    const params = new URLSearchParams({ q: query }); if (role) params.set('role', role);
    return request(`/api/conversations/search/messages?${params}`);
  },
  settings(): Promise<WeimianServerSettings> { return request('/api/settings'); },
  models(): Promise<{items:string[]}> { return request('/api/models'); },
  providerModels(value:{kind:'vision'|'image'|'code'|'code_fallback';base_url:string;api_key?:string|null;protocol?:string}):Promise<{items:string[];all_count:number}>{return request('/api/provider/models',{method:'POST',body:JSON.stringify(value)});},
  workspaceFiles():Promise<{items:Array<{path:string;size:number}>}>{return request('/api/workspace/files');},
  sendPrompt(conversationId:string):Promise<WeimianMessage>{return request('/api/send-prompt',{method:'POST',body:JSON.stringify({conversation_id:conversationId})});},
  workspaceFile(path:string):Promise<{path:string;content:string}>{return request(`/api/workspace/file?path=${encodeURIComponent(path)}`);},
  deleteWorkspaceFile(path:string):Promise<{path:string;deleted:boolean}>{return request(`/api/workspace/file?path=${encodeURIComponent(path)}`,{method:'DELETE'});},
  workspaceDownloadUrl(path:string):string{return `/api/workspace/file-download?path=${encodeURIComponent(path)}`;},
  async workspaceDownloadBlob(path:string):Promise<Blob>{const response=await fetch(`/api/workspace/file-binary?path=${encodeURIComponent(path)}`,{credentials:'same-origin'});if(!response.ok)throw new Error(await errorMessage(response));const value=await response.json() as {content_base64?:string;media_type?:string;size?:number};const encoded=String(value.content_base64||'');if(!encoded)throw new Error('服务器返回了空文件。');const binary=atob(encoded);const bytes=new Uint8Array(binary.length);for(let index=0;index<binary.length;index+=1)bytes[index]=binary.charCodeAt(index);const blob=new Blob([bytes],{type:String(value.media_type||'application/octet-stream')});if(Number(value.size||0)>0&&blob.size===0)throw new Error('服务器返回了空文件。');return blob;},
  saveSettings(value: WeimianServerSettings): Promise<{ok:boolean}> { return request('/api/settings',{method:'PUT',body:JSON.stringify(value)}); },
  setToolPermission(name:string, permission:string): Promise<{ok:boolean}> { return request(`/api/tools/${encodeURIComponent(name)}/permission`,{method:'PUT',body:JSON.stringify({permission})}); },
  testWeather(value:Record<string,unknown>):Promise<any>{return request('/api/weather/test',{method:'POST',body:JSON.stringify(value)});},
  testNotion(value:Record<string,unknown>):Promise<any>{return request('/api/notion/test',{method:'POST',body:JSON.stringify(value)});},
  testXhs(value:Record<string,unknown>):Promise<any>{return request('/api/xhs/test',{method:'POST',body:JSON.stringify(value)});},
  testVision(value:Record<string,unknown>):Promise<any>{return request('/api/vision/test',{method:'POST',body:JSON.stringify(value)});},
  testChat(value:Record<string,unknown>):Promise<any>{return request('/api/chat/test',{method:'POST',body:JSON.stringify(value)});},
  runCloudBackup():Promise<{ok:boolean;filename:string;size:number;completed_at:number}>{return request('/api/backup/cloud/run',{method:'POST'});},
  messageVoice(conversationId:string,messageId:string):Promise<{audio_url:string;transcript:string;charged:boolean}>{return request(`/api/conversations/${conversationId}/messages/${messageId}/voice`,{method:'POST'});},
  minimaxSpeech(text:string):Promise<Blob>{return requestBlob('/api/minimax/speech',{text});},
  coupleItems(kind=''):Promise<{items:WeimianCoupleItem[]}>{return request(`/api/relationships/couple${kind?`?kind=${encodeURIComponent(kind)}`:''}`);},
  /** 情侣空间某一类内容里某个月的（event_date 以 YYYY-MM 开头），心情日历按月翻时用。 */
  coupleMonth(kind:string,month:string):Promise<{items:WeimianCoupleItem[]}>{return request(`/api/relationships/couple?kind=${encodeURIComponent(kind)}&month=${encodeURIComponent(month)}`);},
  healthBand(days=35):Promise<WeimianBand>{return request(`/api/health/band?days=${days}`);},
  periodDays():Promise<WeimianPeriodDays>{return request('/api/health/period');},
  /** 先清 unmark 里的范围，再标 mark 里的范围，一次提交。 */
  changePeriodDays(change:{mark?:WeimianDayRange[];unmark?:WeimianDayRange[]}):Promise<WeimianPeriodDays>{return request('/api/health/period/days',{method:'POST',body:JSON.stringify({mark:change.mark||[],unmark:change.unmark||[]})});},
  addCoupleItem(value:Record<string,unknown>):Promise<WeimianCoupleItem>{return request('/api/relationships/couple',{method:'POST',body:JSON.stringify(value)});},
  updateCoupleItem(id:string,value:Record<string,unknown>):Promise<WeimianCoupleItem>{return request(`/api/relationships/couple/${encodeURIComponent(id)}`,{method:'PATCH',body:JSON.stringify(value)});},
  countdowns():Promise<{today:string;items:WeimianCountdown[]}>{return request('/api/relationships/countdowns');},
  addCountdown(value:WeimianCountdownInput):Promise<WeimianCountdown>{return request('/api/relationships/countdowns',{method:'POST',body:JSON.stringify(value)});},
  updateCountdown(id:string,value:WeimianCountdownInput):Promise<WeimianCountdown>{return request(`/api/relationships/countdowns/${encodeURIComponent(id)}`,{method:'PATCH',body:JSON.stringify(value)});},
  deleteCountdown(id:string):Promise<{ok:boolean}>{return request(`/api/relationships/countdowns/${encodeURIComponent(id)}`,{method:'DELETE'});},
  deleteCoupleItem(id:string):Promise<{ok:boolean}>{return request(`/api/relationships/couple/${encodeURIComponent(id)}`,{method:'DELETE'});},
  ledger(period?:string):Promise<WeimianLedger>{return request(`/api/relationships/ledger${period?`?period=${encodeURIComponent(period)}`:''}`);},
  addLedgerAccount(value:Record<string,unknown>):Promise<WeimianLedgerAccount>{return request('/api/relationships/ledger/accounts',{method:'POST',body:JSON.stringify(value)});},
  updateLedgerAccount(id:string,value:Record<string,unknown>):Promise<WeimianLedgerAccount>{return request(`/api/relationships/ledger/accounts/${encodeURIComponent(id)}`,{method:"PATCH",body:JSON.stringify(value)});},
  ledgerAccount(id:string):Promise<{account:WeimianLedgerAccount;entries:WeimianLedgerEntry[]}>{return request(`/api/relationships/ledger/accounts/${encodeURIComponent(id)}`);},
  deleteLedgerAccount(id:string):Promise<{ok:boolean}>{return request(`/api/relationships/ledger/accounts/${encodeURIComponent(id)}`,{method:'DELETE'});},
  addLedgerEntry(value:Record<string,unknown>):Promise<{ok:boolean;id:string}>{return request('/api/relationships/ledger/entries',{method:'POST',body:JSON.stringify(value)});},
  transferLedger(value:Record<string,unknown>):Promise<{ok:boolean;id:string}>{return request('/api/relationships/ledger/transfers',{method:'POST',body:JSON.stringify(value)});},
  deleteLedgerEntry(id:string):Promise<{ok:boolean}>{return request(`/api/relationships/ledger/entries/${encodeURIComponent(id)}`,{method:'DELETE'});},
  updateLedgerEntry(id:string,value:Record<string,unknown>):Promise<{ok:boolean;id:string}>{return request(`/api/relationships/ledger/entries/${encodeURIComponent(id)}`,{method:'PATCH',body:JSON.stringify(value)});},
  addLedgerCategory(value:Record<string,unknown>):Promise<WeimianLedgerCategory>{return request('/api/relationships/ledger/categories',{method:'POST',body:JSON.stringify(value)});},
  updateLedgerCategory(id:string,value:Record<string,unknown>):Promise<WeimianLedgerCategory>{return request(`/api/relationships/ledger/categories/${encodeURIComponent(id)}`,{method:"PATCH",body:JSON.stringify(value)});},
  deleteLedgerCategory(id:string,value:Record<string,unknown>):Promise<{ok:boolean;affected_entries:number}>{return request(`/api/relationships/ledger/categories/${encodeURIComponent(id)}/delete`,{method:"POST",body:JSON.stringify(value)});},
  setLedgerBudget(value:Record<string,unknown>):Promise<{ok:boolean;id:string}>{return request('/api/relationships/ledger/budgets',{method:'PUT',body:JSON.stringify(value)});},
  ledgerSettings():Promise<WeimianLedgerSettings>{return request('/api/relationships/ledger/settings');},
  updateLedgerSettings(value:Record<string,unknown>):Promise<{ok:boolean}&WeimianLedgerSettings>{return request('/api/relationships/ledger/settings',{method:'PUT',body:JSON.stringify(value)});},
  ledgerTemplates(kind?:'expense'|'income'):Promise<{items:WeimianLedgerTemplate[]}>{return request(`/api/relationships/ledger/templates${kind?`?kind=${encodeURIComponent(kind)}`:''}`);},
  addLedgerTemplate(value:Record<string,unknown>):Promise<WeimianLedgerTemplate>{return request('/api/relationships/ledger/templates',{method:'POST',body:JSON.stringify(value)});},
  updateLedgerTemplate(id:string,value:Record<string,unknown>):Promise<WeimianLedgerTemplate>{return request(`/api/relationships/ledger/templates/${encodeURIComponent(id)}`,{method:'PATCH',body:JSON.stringify(value)});},
  deleteLedgerTemplate(id:string):Promise<{ok:boolean}>{return request(`/api/relationships/ledger/templates/${encodeURIComponent(id)}`,{method:'DELETE'});},
  addLedgerInstallment(value:Record<string,unknown>):Promise<WeimianLedgerInstallmentPlan>{return request('/api/relationships/ledger/installments',{method:'POST',body:JSON.stringify(value)});},
  updateLedgerInstallmentItem(id:string,value:Record<string,unknown>):Promise<WeimianLedgerInstallmentItem>{return request(`/api/relationships/ledger/installments/items/${encodeURIComponent(id)}`,{method:'PATCH',body:JSON.stringify(value)});},
  postLedgerInstallmentItem(id:string):Promise<{ok:boolean;id:string;entry_id:string}>{return request(`/api/relationships/ledger/installments/items/${encodeURIComponent(id)}/post`,{method:'POST'});},
  deleteLedgerInstallment(id:string):Promise<{ok:boolean}>{return request(`/api/relationships/ledger/installments/${encodeURIComponent(id)}`,{method:'DELETE'});},
  ledgerExportUrl():string{return '/api/relationships/ledger/export';},
  carryLedgerBudget(value:Record<string,unknown>):Promise<{ok:boolean;id:string;amount:number}>{return request('/api/relationships/ledger/budgets/carry',{method:'POST',body:JSON.stringify(value)});},
  undoLedgerCarry(id:string):Promise<{ok:boolean}>{return request(`/api/relationships/ledger/budgets/carry/${encodeURIComponent(id)}/undo`,{method:'POST'});},
  addSavingsGoal(value:Record<string,unknown>):Promise<{ok:boolean;id:string}>{return request('/api/relationships/ledger/savings-goals',{method:'POST',body:JSON.stringify(value)});},
  updateSavingsGoal(id:string,value:Record<string,unknown>):Promise<{ok:boolean}>{return request(`/api/relationships/ledger/savings-goals/${encodeURIComponent(id)}`,{method:'PATCH',body:JSON.stringify(value)});},
  addShoppingItem(value:Record<string,unknown>):Promise<{ok:boolean;id:string}>{return request('/api/relationships/ledger/shopping-items',{method:'POST',body:JSON.stringify(value)});},
  updateShoppingItem(id:string,value:Record<string,unknown>):Promise<{ok:boolean}>{return request(`/api/relationships/ledger/shopping-items/${encodeURIComponent(id)}`,{method:'PATCH',body:JSON.stringify(value)});},
  mcps():Promise<{items:WeimianMcp[]}>{return request('/api/mcp');},
  testMcp(value:Record<string,unknown>):Promise<any>{return request('/api/mcp/test',{method:'POST',body:JSON.stringify(value)});},
  addMcp(value:Record<string,unknown>):Promise<any>{return request('/api/mcp',{method:'POST',body:JSON.stringify(value)});},
  toggleMcp(id:string):Promise<any>{return request(`/api/mcp/${encodeURIComponent(id)}`,{method:'PATCH'});},
  deleteMcp(id:string):Promise<any>{return request(`/api/mcp/${encodeURIComponent(id)}`,{method:'DELETE'});},
  status():Promise<WeimianSystemStatus>{return request('/api/status');},
  logout():Promise<{ok:boolean}>{return request('/api/auth/logout',{method:'POST'});},
  changePassword(old_password:string,new_password:string):Promise<{ok:boolean}>{return request('/api/auth/password',{method:'POST',body:JSON.stringify({old_password,new_password})});},

  createConversation(title = '新的对话'): Promise<WeimianConversation> {
    return request('/api/conversations', {
      method: 'POST',
      body: JSON.stringify({ title }),
    });
  },

  conversation(id: string, before?: string | null, focus?: string | null): Promise<WeimianConversationDetail> {
    const params = new URLSearchParams();
    if (before) params.set('before', before);
    if (focus) params.set('focus', focus);
    const query = params.toString() ? `?${params.toString()}` : '';
    return request(`/api/conversations/${encodeURIComponent(id)}${query}`);
  },

  archiveConversation(id: string): Promise<void> {
    return request(`/api/conversations/${encodeURIComponent(id)}`, { method: 'DELETE' });
  },
  renameConversation(id:string,title:string):Promise<WeimianConversation>{return request(`/api/conversations/${encodeURIComponent(id)}`,{method:'PATCH',body:JSON.stringify({title})});},
  restoreConversation(id:string):Promise<WeimianConversation>{return request(`/api/conversations/${encodeURIComponent(id)}/restore`,{method:'POST'});},

  async sendMessage(
    conversationId: string,
    content: string,
    onEvent: (event: WeimianStreamEvent) => void,
    model: string | null = null,
    signal?: AbortSignal,
    quotedMessageId?: string | null,
  ): Promise<void> {
    if (!csrfToken) await refreshCsrfToken();
    const response = await fetch(`/api/conversations/${encodeURIComponent(conversationId)}/messages`, {
      method: 'POST',
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRF-Token': csrfToken,
      },
      body: JSON.stringify({ content, model, client_request_id: crypto.randomUUID(), quoted_message_id: quotedMessageId || null }),
      signal,
    });
    if (!response.ok) throw new Error(await errorMessage(response));
    if (!response.body) throw new Error('浏览器没有收到流式回复。');

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    while (true) {
      const { done, value } = await reader.read();
      buffer += decoder.decode(value || new Uint8Array(), { stream: !done });
      const lines = buffer.split('\n');
      buffer = lines.pop() || '';
      for (const line of lines) {
        if (line.trim()) onEvent(JSON.parse(line) as WeimianStreamEvent);
      }
      if (done) break;
    }
    if (buffer.trim()) onEvent(JSON.parse(buffer) as WeimianStreamEvent);
  },
  queueMessage(conversationId: string, content: string, quotedMessageId?: string | null): Promise<WeimianMessage> {
    return request(`/api/conversations/${encodeURIComponent(conversationId)}/messages/queue`, {
      method: 'POST', body: JSON.stringify({ content, client_request_id: crypto.randomUUID(), model: null, quoted_message_id: quotedMessageId || null }),
    });
  },
  deleteMessage(conversationId: string, messageId: string): Promise<void> {
    return request(`/api/conversations/${encodeURIComponent(conversationId)}/messages/${encodeURIComponent(messageId)}`, { method: 'DELETE' });
  },
  editMessage(conversationId: string, messageId: string, content: string): Promise<{id:string;content:string;updated_at:number}> {
    return request(`/api/conversations/${encodeURIComponent(conversationId)}/messages/${encodeURIComponent(messageId)}`, { method: 'PATCH', body: JSON.stringify({ content }) });
  },
  deleteMessages(conversationId: string, messageIds: string[]): Promise<{deleted:number}> {
    return request(`/api/conversations/${encodeURIComponent(conversationId)}/messages/delete-batch`, { method: 'POST', body: JSON.stringify({ message_ids: messageIds }) });
  },
  async rerollMessage(conversationId: string, messageId: string, onEvent: (event: WeimianStreamEvent) => void, signal?: AbortSignal): Promise<void> {
    if (!csrfToken) await refreshCsrfToken();
    const response = await fetch(`/api/conversations/${encodeURIComponent(conversationId)}/messages/${encodeURIComponent(messageId)}/reroll`, {
      method: 'POST', credentials: 'same-origin', signal,
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrfToken }, body: JSON.stringify({ model: null }),
    });
    if (!response.ok) throw new Error(await errorMessage(response));
    if (!response.body) throw new Error('浏览器没有收到流式回复。');
    const reader = response.body.getReader(), decoder = new TextDecoder(); let buffer = '';
    while (true) {
      const { done, value } = await reader.read(); buffer += decoder.decode(value || new Uint8Array(), { stream: !done });
      const lines = buffer.split('\n'); buffer = lines.pop() || '';
      for (const line of lines) if (line.trim()) onEvent(JSON.parse(line) as WeimianStreamEvent);
      if (done) break;
    }
    if (buffer.trim()) onEvent(JSON.parse(buffer) as WeimianStreamEvent);
  },
  async replyToConversation(conversationId: string, onEvent: (event: WeimianStreamEvent) => void, signal?: AbortSignal): Promise<void> {
    if (!csrfToken) await refreshCsrfToken();
    const response = await fetch(`/api/conversations/${encodeURIComponent(conversationId)}/reply`, {
      method: 'POST', credentials: 'same-origin', signal,
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrfToken }, body: JSON.stringify({ model: null }),
    });
    if (!response.ok) throw new Error(await errorMessage(response));
    if (!response.body) throw new Error('浏览器没有收到流式回复。');
    const reader = response.body.getReader(), decoder = new TextDecoder(); let buffer = '';
    while (true) {
      const { done, value } = await reader.read(); buffer += decoder.decode(value || new Uint8Array(), { stream: !done });
      const lines = buffer.split('\n'); buffer = lines.pop() || '';
      for (const line of lines) if (line.trim()) onEvent(JSON.parse(line) as WeimianStreamEvent);
      if (done) break;
    }
    if (buffer.trim()) onEvent(JSON.parse(buffer) as WeimianStreamEvent);
  },
  startReplyJob(conversationId:string):Promise<WeimianReplyJob>{
    return request(`/api/conversations/${encodeURIComponent(conversationId)}/reply-jobs`,{method:'POST',body:JSON.stringify({model:null})});
  },
  activeReplyJob(conversationId:string):Promise<WeimianReplyJob|null>{
    return request(`/api/conversations/${encodeURIComponent(conversationId)}/reply-jobs/active`);
  },
  /** 停掉这段对话所有后台回复，并清掉还在"生成中"的占位消息。 */
  cancelReplyJobs(conversationId:string):Promise<{cancelled:number}>{
    return request(`/api/conversations/${encodeURIComponent(conversationId)}/reply-jobs/cancel`,{method:'POST',body:JSON.stringify({})});
  },
  replyJob(conversationId:string,jobId:string):Promise<WeimianReplyJob>{
    return request(`/api/conversations/${encodeURIComponent(conversationId)}/reply-jobs/${encodeURIComponent(jobId)}`);
  },
};
