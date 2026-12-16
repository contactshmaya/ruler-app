// D-101 feedback from any screen. STUB (T-013): the cloud engine has no feedback route yet, so notes wait in a device
// outbox (screen id, time, text, job / photo id when there is one – never a photo) until that route exists.
import type { FeedbackNote } from '../core/api';
import { deviceKv } from './storage';

const KEY = 'ruler.feedback.outbox';
const MAX = 50;

export async function saveFeedback(note: FeedbackNote): Promise<void> {
  let list: FeedbackNote[] = [];
  try { list = JSON.parse(deviceKv.get(KEY) ?? '[]') as FeedbackNote[]; } catch { list = []; }
  list.push({ ...note, text: note.text.slice(0, 5000) });
  deviceKv.set(KEY, JSON.stringify(list.slice(-MAX)));
}
