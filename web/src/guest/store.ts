/**
 * 游客模式的本地存储：访客产生的所有数据只存在访客自己的浏览器里。
 *
 * - 优先 IndexedDB（容量大，能存图片 data URL）；
 * - IndexedDB 不可用时退到 localStorage；
 * - 都不可用（比如部分无痕模式）时只放内存，刷新后回到示例数据。
 *
 * 第一次打开、或者数据版本对不上时，自动载入 seed.ts 生成的示例数据。
 */
import { createSeed, GUEST_VERSION, type GuestState } from './seed';

const DB_NAME = 'weimian_guest';
const STORE = 'state';
const KEY = 'current';
const LS_KEY = 'weimian-guest-state';
const MODE_KEY = 'weimian-guest-mode';

/**
 * 是否处于游客模式：
 * - 构建时 VITE_GUEST_MODE=1（GitHub Pages 用这个）一律是游客模式；
 * - 否则看地址栏 ?guest=1 / ?guest=0，选择会记在 localStorage 里。
 */
export function isGuestMode(): boolean {
  // 写成 import.meta.env.VITE_GUEST_MODE 原样，Vite 构建时才会静态替换。
  if (import.meta.env.VITE_GUEST_MODE === '1') return true;
  try {
    const flag = new URLSearchParams(window.location.search).get('guest');
    if (flag === '1') { localStorage.setItem(MODE_KEY, '1'); return true; }
    if (flag === '0') { localStorage.removeItem(MODE_KEY); return false; }
    return localStorage.getItem(MODE_KEY) === '1';
  } catch {
    return false;
  }
}

export type GuestBackendKind = 'indexeddb' | 'localstorage' | 'memory';
export type GuestBackend = {
  kind: GuestBackendKind;
  read(): Promise<unknown>;
  write(value: GuestState): Promise<void>;
  clear(): Promise<void>;
};

const idbRequest = <T>(req: IDBRequest<T>) => new Promise<T>((resolve, reject) => {
  req.onsuccess = () => resolve(req.result);
  req.onerror = () => reject(req.error);
});

function indexedDbBackend(): GuestBackend {
  let dbPromise: Promise<IDBDatabase> | null = null;
  const open = () => {
    if (!dbPromise) {
      const req = indexedDB.open(DB_NAME, 1);
      req.onupgradeneeded = () => { if (!req.result.objectStoreNames.contains(STORE)) req.result.createObjectStore(STORE); };
      dbPromise = idbRequest(req);
      dbPromise.catch(() => { dbPromise = null; });
    }
    return dbPromise;
  };
  const done = (tx: IDBTransaction) => new Promise<void>((resolve, reject) => {
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
    tx.onabort = () => reject(tx.error);
  });
  return {
    kind: 'indexeddb',
    async read() { const db = await open(); return idbRequest(db.transaction(STORE, 'readonly').objectStore(STORE).get(KEY)); },
    async write(value) { const db = await open(); const tx = db.transaction(STORE, 'readwrite'); tx.objectStore(STORE).put(value, KEY); await done(tx); },
    async clear() { const db = await open(); const tx = db.transaction(STORE, 'readwrite'); tx.objectStore(STORE).delete(KEY); await done(tx); },
  };
}

function localStorageBackend(): GuestBackend {
  return {
    kind: 'localstorage',
    async read() { const raw = localStorage.getItem(LS_KEY); return raw ? JSON.parse(raw) : undefined; },
    async write(value) { localStorage.setItem(LS_KEY, JSON.stringify(value)); },
    async clear() { localStorage.removeItem(LS_KEY); },
  };
}

export function memoryBackend(): GuestBackend {
  let saved: GuestState | undefined;
  return {
    kind: 'memory',
    async read() { return saved ? JSON.parse(JSON.stringify(saved)) : undefined; },
    async write(value) { saved = JSON.parse(JSON.stringify(value)); },
    async clear() { saved = undefined; },
  };
}

function localStorageUsable(): boolean {
  try {
    const probe = '__weimian_guest_probe__';
    localStorage.setItem(probe, '1');
    localStorage.removeItem(probe);
    return true;
  } catch {
    return false;
  }
}

/** 依次尝试 IndexedDB → localStorage → 内存，挑第一个真能读写的。 */
async function pickBackend(): Promise<GuestBackend> {
  if (typeof indexedDB !== 'undefined') {
    const idb = indexedDbBackend();
    try { await idb.read(); return idb; } catch { /* 打不开就往下退 */ }
  }
  if (typeof localStorage !== 'undefined' && localStorageUsable()) return localStorageBackend();
  return memoryBackend();
}

let backend: GuestBackend | null = null;
let state: GuestState | null = null;
let loading: Promise<GuestState> | null = null;
let writeChain: Promise<void> = Promise.resolve();
const resetListeners = new Set<() => void>();

const isValidState = (value: unknown): value is GuestState => {
  if (!value || typeof value !== 'object') return false;
  const v = value as Partial<GuestState>;
  return v.version === GUEST_VERSION && Array.isArray(v.conversations) && !!v.messages && !!v.vocab && Array.isArray(v.plans);
};

async function currentBackend(): Promise<GuestBackend> {
  if (!backend) backend = await pickBackend();
  return backend;
}

/** 读当前游客数据；第一次调用时从本地载入，没有就生成示例数据并立刻存下。 */
export function guestState(): Promise<GuestState> {
  if (state) return Promise.resolve(state);
  if (!loading) {
    loading = (async () => {
      const store = await currentBackend();
      let saved: unknown;
      try { saved = await store.read(); } catch { saved = undefined; }
      if (isValidState(saved)) {
        state = saved;
      } else {
        state = createSeed();
        await persist();
      }
      return state;
    })();
    loading.catch(() => { loading = null; });
  }
  return loading;
}

/** 把当前内存里的数据排队写回本地。写入按顺序执行，不会旧数据盖新数据。 */
function persist(): Promise<void> {
  if (!state) return writeChain;
  const snapshot = JSON.parse(JSON.stringify(state)) as GuestState;
  writeChain = writeChain
    .then(async () => { const store = await currentBackend(); await store.write(snapshot); })
    .catch(error => { console.warn('游客数据没能写入本地存储', error); });
  return writeChain;
}

const changeListeners = new Set<() => void>();

/** 改数据：在回调里直接修改 state，结束后自动写回本地，写完再通知页面。 */
export async function mutateGuest<T>(change: (draft: GuestState) => T): Promise<T> {
  const draft = await guestState();
  const result = change(draft);
  await persist();
  changeListeners.forEach(listener => { try { listener(); } catch { /* 单个监听出错不影响别的 */ } });
  return result;
}

/** 游客数据改过并写回本地后通知页面（聊天里写了记忆、加了计划等）；返回取消订阅函数。 */
export function onGuestChange(listener: () => void): () => void {
  changeListeners.add(listener);
  return () => { changeListeners.delete(listener); };
}

/** 生成一个本地唯一的 ID（存在 state.seq 里，刷新后也不会重复）。 */
export function nextGuestId(draft: GuestState, prefix: string): string {
  draft.seq += 1;
  return `${prefix}-${draft.seq}`;
}

/** 「重置示例数据」：丢掉访客产生的所有记录，换回一份新的示例数据。 */
export async function resetGuestData(): Promise<GuestState> {
  await guestState().catch(() => undefined);
  state = createSeed();
  loading = Promise.resolve(state);
  await persist();
  resetListeners.forEach(listener => { try { listener(); } catch { /* 单个监听出错不影响别的 */ } });
  return state;
}

/** 重置后通知页面重新读数据；返回取消订阅函数。 */
export function onGuestReset(listener: () => void): () => void {
  resetListeners.add(listener);
  return () => { resetListeners.delete(listener); };
}

export async function guestBackendKind(): Promise<GuestBackendKind> {
  return (await currentBackend()).kind;
}

/** 只给测试用：换存储后端并清空内存状态。 */
export function __setGuestBackendForTests(next: GuestBackend | null): void {
  backend = next;
  state = null;
  loading = null;
  writeChain = Promise.resolve();
  resetListeners.clear();
}
