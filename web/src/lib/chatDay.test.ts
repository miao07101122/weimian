import { describe, it, expect } from 'vitest';
import { chatDay } from './chatDay';
describe('chat day boundaries', () => {
 it('splits at Shanghai midnight even on a UTC device', () => {
  expect(chatDay(Date.parse('2026-10-21T15:59:59Z') / 1000)).toBe('2026-10-21');
  expect(chatDay(Date.parse('2026-10-21T16:00:00Z') / 1000)).toBe('2026-10-22');
 });
 it('uses the configured timezone and keeps old absolute dates stable', () => {
  expect(chatDay(Date.parse('2026-10-21T16:00:00Z') / 1000, 'UTC')).toBe('2026-10-21');
  expect(chatDay(Date.parse('2025-12-31T16:00:00Z') / 1000, 'bad-zone')).toBe('2026-01-01');
 });
});
