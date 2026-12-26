const TAMIL_SCRIPT = /[\u0b80-\u0bff]/;
const HINDI_SCRIPT = /[\u0900-\u097f]/;
const TAMIL_WORDS = /\b(?:enakku|rendu|venum|pannu|idha|cart\s+la)\b/i;
const HINGLISH_WORDS = /\b(?:bhai|mujhe|mujhko|mere|meri|mera|chahiye|chaahiye|kya|hai|hain|kuch|koi|kaisa|kaisi|karo|kardo|jodo)\b|\bke\s+andar\b|\b(?:ek\s+aur|aur\s+add|add\s+kar|kar\s+do|mein\s+kya\s+hai)\b/i;

export type GenieLanguage = 'en-IN' | 'ta-IN' | 'hi-IN' | 'hi-Latn-IN';

export function detectGenieLanguage(text: string, selected: string = 'en-IN'): GenieLanguage {
  if (TAMIL_SCRIPT.test(text) || TAMIL_WORDS.test(text)) return 'ta-IN';
  if (HINDI_SCRIPT.test(text)) return 'hi-IN';
  if (HINGLISH_WORDS.test(text)) return 'hi-Latn-IN';
  return (['en-IN', 'ta-IN', 'hi-IN', 'hi-Latn-IN'] as string[]).includes(selected)
    ? selected as GenieLanguage
    : 'en-IN';
}

export function speechRecognitionLanguage(language: GenieLanguage): string {
  // Web Speech implementations generally expose hi-IN, not a Hinglish locale.
  return language === 'hi-Latn-IN' ? 'hi-IN' : language;
}
