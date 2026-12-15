// 本机小数据（我的头像、自定义背景）存在浏览器 IndexedDB，服务器不保存。
import type React from 'react';
const DB_NAME = 'weimian_web';
const STORE = 'kv';

export interface UserProfile {
  name: string;
  avatar: string;
}

const request = <T>(req: IDBRequest<T>) =>
  new Promise<T>((resolve, reject) => {
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });

let dbPromise: Promise<IDBDatabase> | null = null;
const openDB = () => {
  if (!dbPromise) {
    const req = indexedDB.open(DB_NAME, 1);
    req.onupgradeneeded = () => req.result.createObjectStore(STORE);
    dbPromise = request(req);
    dbPromise.catch(() => { dbPromise = null; });
  }
  return dbPromise;
};

export async function getItem<T>(key: string): Promise<T | undefined> {
  const db = await openDB();
  return request(db.transaction(STORE, 'readonly').objectStore(STORE).get(key)) as Promise<T | undefined>;
}

export async function setItem(key: string, value: unknown): Promise<void> {
  const db = await openDB();
  const tx = db.transaction(STORE, 'readwrite');
  tx.objectStore(STORE).put(value, key);
  await new Promise<void>((resolve, reject) => {
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
  });
}

const blobToDataUrl = (blob: Blob) =>
  new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ''));
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });

const PROFILE_KEY = 'user_profile';
export const DEFAULT_PROFILE: UserProfile = { name: '', avatar: '' };

export async function loadUserProfile(): Promise<UserProfile> {
  const saved = await getItem<UserProfile>(PROFILE_KEY);
  return saved ? { ...DEFAULT_PROFILE, ...saved } : DEFAULT_PROFILE;
}

export const saveUserProfile = (profile: UserProfile) => setItem(PROFILE_KEY, profile);

// AI 头像：服务器上有原图，但每次刷新都去拉太慢，第一次拿到后存一份在本机。
// 按服务器地址记，地址变了（在别的设备换了头像）才重新下载。
const COMPANION_AVATAR_KEY = 'companion_avatar';
type CachedAvatar = { src: string; data: string };

export async function saveCompanionAvatarFile(src: string, file: Blob): Promise<void> {
  try {
    await setItem(COMPANION_AVATAR_KEY, { src, data: await blobToDataUrl(file) } satisfies CachedAvatar);
  } catch {
    // 本机存不了就下次再从服务器取。
  }
}

export async function localCompanionAvatar(src?: string | null): Promise<string | null> {
  if (!src) return null;
  try {
    const cached = await getItem<CachedAvatar>(COMPANION_AVATAR_KEY);
    if (cached?.src === src && cached.data) return cached.data;
    const response = await fetch(src, { credentials: 'same-origin' });
    if (!response.ok) return src;
    const blob = await response.blob();
    await saveCompanionAvatarFile(src, blob);
    return await blobToDataUrl(blob);
  } catch {
    return src;
  }
}

// 自定义背景（主页、聊天、情侣空间顶部）也只存在本机，和头像一样换设备要重新设置。
export type BackgroundKey = 'home' | 'chat' | 'couple';
export type Backgrounds = Partial<Record<BackgroundKey, string>>;
const BACKGROUNDS_KEY = 'backgrounds';

export const loadBackgrounds = async (): Promise<Backgrounds> => (await getItem<Backgrounds>(BACKGROUNDS_KEY)) || {};
export const saveBackgrounds = (value: Backgrounds) => setItem(BACKGROUNDS_KEY, value);

/** 手机照片动辄几 MB，存之前缩到最长边 1600、转 JPEG。 */
export async function shrinkImage(file: File, maxSide = 1600): Promise<string> {
  const bitmap = await createImageBitmap(file);
  try {
    const scale = Math.min(1, maxSide / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement('canvas');
    canvas.width = Math.round(bitmap.width * scale);
    canvas.height = Math.round(bitmap.height * scale);
    canvas.getContext('2d')!.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL('image/jpeg', 0.85);
  } finally {
    bitmap.close();
  }
}

/** 背景图的 CSS；没设置时返回 undefined，用页面原来的底色。 */
export const backgroundStyle = (url?: string): React.CSSProperties | undefined =>
  url ? { backgroundImage: `url("${url}")`, backgroundSize: 'cover', backgroundPosition: 'center' } : undefined;
