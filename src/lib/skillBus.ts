/**
 * Lightweight UI event bus for cross-component Skill discovery & Composer actions:
 * - "Try in chat" buttons inside SkillHelpModal populate & focus the active Composer.
 * - "Help / Know what skill to use" triggers open SkillHelpModal from the `/` popover or Mascot menu.
 */

type ComposerInsertHandler = (text: string) => void;
type SkillHelpOpenHandler = (initialCommand?: string) => void;

const insertHandlers = new Set<ComposerInsertHandler>();
const helpHandlers = new Set<SkillHelpOpenHandler>();

export function onComposerInsert(handler: ComposerInsertHandler): () => void {
  insertHandlers.add(handler);
  return () => insertHandlers.delete(handler);
}

export function emitComposerInsert(text: string): void {
  for (const h of insertHandlers) h(text);
}

export function onOpenSkillHelp(handler: SkillHelpOpenHandler): () => void {
  helpHandlers.add(handler);
  return () => helpHandlers.delete(handler);
}

export function emitOpenSkillHelp(initialCommand?: string): void {
  for (const h of helpHandlers) h(initialCommand);
}
