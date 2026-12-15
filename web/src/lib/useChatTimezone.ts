import { useEffect, useState } from 'react';
import { WeimianBackend } from './weimianBackend';

/**
 * 服务器设置里的时区（聊天、账本显示时分都用它，不用设备自己的时区）。
 * reloadKey 变化时重新拉一次设置（聊天传 auth，登录状态变了就刷新）。
 */
export function useChatTimezone(reloadKey?: unknown): string {
  const [zone, setZone] = useState('Asia/Shanghai');
  useEffect(() => {
    let active = true;
    WeimianBackend.settings().then(value => { if (active) setZone(value.timezone || 'Asia/Shanghai'); }).catch(() => {});
    return () => { active = false; };
  }, [reloadKey]);
  return zone;
}
