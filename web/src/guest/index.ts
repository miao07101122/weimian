/**
 * 游客模式入口：注册全部本地接口、接管 fetch、预先载入（或生成）本地示例数据。
 * main.tsx 只在 isGuestMode() 为真时动态 import 本文件，普通部署不受影响。
 */
import { installGuestFetch } from './mockApi';
import './studyMock';
import './chatMock';
import './ledgerMock';
import './coupleMock';
import './extraMock';
import { guestState } from './store';

export { isGuestMode, resetGuestData, onGuestReset, guestBackendKind } from './store';
export { handleGuestRequest } from './mockApi';

export async function startGuestMode(): Promise<void> {
  installGuestFetch();
  await guestState();
}
