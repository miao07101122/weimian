import { useEffect, useState } from 'react';

/** 当前时间，每到整分钟刷新一次。 */
export function useNow(): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    let timer = 0;
    const tick = () => {
      const current = new Date();
      setNow(current);
      timer = window.setTimeout(tick, 60_000 - (current.getSeconds() * 1000 + current.getMilliseconds()) + 50);
    };
    timer = window.setTimeout(tick, 60_000 - (new Date().getSeconds() * 1000) + 50);
    return () => window.clearTimeout(timer);
  }, []);
  return now;
}

export const pad2 = (n: number) => n.toString().padStart(2, '0');
