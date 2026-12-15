import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowLeft, Camera, FloppyDisk } from '@phosphor-icons/react';
import { useShell } from '../shell/ShellContext';
import { WeimianBackend, type WeimianCompanionProfile } from '../lib/weimianBackend';

const emptyProfile: WeimianCompanionProfile = { name: '', persona: '', avatar_url: null, user_name: '' };

const WeimianCharacterSettings: React.FC = () => {
  const { closeApp, refreshNames } = useShell();
  const [profile, setProfile] = useState<WeimianCompanionProfile>(emptyProfile);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState('');
  const fileRef = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try { setProfile(await WeimianBackend.companionProfile()); setMessage(''); }
    catch (reason) { setMessage(reason instanceof Error ? reason.message : String(reason)); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    const name = profile.name.trim();
    if (!name) { setMessage('名字不能为空。'); return; }
    setSaving(true);
    try {
      await WeimianBackend.updateCompanionProfile({ name, persona: profile.persona.trim(), user_name: (profile.user_name || '').trim() });
      await load();
      refreshNames();
      setMessage('人设已经保存。返回桌面后会同步显示。');
    } catch (reason) { setMessage(reason instanceof Error ? reason.message : String(reason)); }
    finally { setSaving(false); }
  };

  const upload = async (file?: File) => {
    if (!file) return;
    setSaving(true);
    try {
      await WeimianBackend.uploadCompanionAvatar(file);
      await load();
      setMessage('头像已经更新。');
    } catch (reason) { setMessage(reason instanceof Error ? reason.message : String(reason)); }
    finally { setSaving(false); if (fileRef.current) fileRef.current.value = ''; }
  };

  return (
    <div className="h-full overflow-y-auto bg-[radial-gradient(circle_at_top,#3b3048_0,#19151f_42%,#0d0b10_100%)] text-white">
      <header className="sticky top-0 z-10 px-3 pb-3 pt-9 bg-[#0d0b10]/65 backdrop-blur-xl flex items-center gap-3">
        <button onClick={closeApp} className="p-2 rounded-full bg-white/10"><ArrowLeft size={21} /></button>
        <div><div className="font-semibold">{!loading && profile.name.trim() ? `${profile.name.trim()}的人设` : '人设'}</div><div className="text-[10px] text-white/45">服务器资料 · 所有设备共用</div></div>
      </header>
      <form onSubmit={save} className="mx-auto w-full max-w-xl p-5 pb-16">
        <section className="rounded-[30px] border border-white/10 bg-white/[.08] p-5 backdrop-blur-2xl shadow-2xl">
          <div className="flex flex-col items-center">
            <button type="button" onClick={() => fileRef.current?.click()} className="group relative h-28 w-28 overflow-hidden rounded-[34px] bg-gradient-to-br from-accent-400 via-rose-200 to-amber-200 shadow-[0_0_45px_rgba(177,125,255,.35)]">
              {profile.avatar_url ? <img src={profile.avatar_url} className="h-full w-full object-cover" /> : <span className="text-4xl font-semibold text-white/80">{profile.name.slice(0, 1)}</span>}
              <span className="absolute inset-x-0 bottom-0 flex items-center justify-center gap-1 bg-black/55 py-2 text-[10px]"><Camera size={13} />更换头像</span>
            </button>
            <input ref={fileRef} hidden type="file" accept="image/png,image/jpeg,image/webp" onChange={event => void upload(event.target.files?.[0])} />
            <p className="mt-3 text-[10px] text-white/35">PNG、JPEG 或 WebP，最大 5MB</p>
          </div>

          {loading ? <p className="mt-8 text-center text-sm text-white/45">正在读取人设…</p> : <div className="mt-8 space-y-5">
            <label className="block"><span className="mb-2 block text-xs text-white/55">TA 的名字</span><input value={profile.name} maxLength={40} onChange={event => setProfile({ ...profile, name: event.target.value })} className="w-full rounded-2xl border border-white/10 bg-black/20 px-4 py-3 outline-none focus:border-accent-300/60" /></label>
            <label className="block"><span className="mb-2 block text-xs text-white/55">我的名字</span><input value={profile.user_name || ''} maxLength={40} onChange={event => setProfile({ ...profile, user_name: event.target.value })} placeholder="TA 怎么称呼你；不填界面上显示“我”" className="w-full rounded-2xl border border-white/10 bg-black/20 px-4 py-3 outline-none focus:border-accent-300/60" /></label>
            <label className="block"><span className="mb-2 block text-xs text-white/55">核心人设</span><textarea value={profile.persona} rows={12} maxLength={12000} onChange={event => setProfile({ ...profile, persona: event.target.value })} placeholder="写下他是谁、你们是什么关系、说话的感觉，以及不能被改变的核心。" className="w-full resize-y rounded-2xl border border-white/10 bg-black/20 px-4 py-3 text-sm leading-6 outline-none focus:border-accent-300/60" /></label>
          </div>}
        </section>
        {message && <p className="mt-4 rounded-2xl border border-white/10 bg-white/[.07] px-4 py-3 text-xs text-white/70">{message}</p>}
        <button disabled={loading || saving} className="mt-4 flex w-full items-center justify-center gap-2 rounded-2xl bg-white py-3.5 font-semibold text-stone-900 disabled:opacity-40"><FloppyDisk size={18} />{saving ? '正在保存…' : '保存人设'}</button>
      </form>
    </div>
  );
};

export default WeimianCharacterSettings;
