/**
 * Local image mapping for the 46 canonical foods in backend/data/dishes.json.
 * Dataset size/variant stays independent of this list: Regular, Large, Special,
 * and Combo records all resolve to their canonical dish image.
 */
export const FOOD_IMAGE_MAP = {
  'aloo paratha': '01_aloo_paratha.jpg',
  'bhel puri': '02_bhel_puri.jpg',
  'butter chicken': '03_butter_chicken.jpg',
  'chettinad chicken': '04_chettinad_chicken.jpg',
  'chicken kathi roll': '05_chicken_kathi_roll.jpg',
  'chilli paneer': '06_chilli_paneer.jpg',
  'chocolate brownie': '07_chocolate_brownie.jpg',
  'chole bhature': '08_chole_bhature.jpg',
  'crab masala': '09_crab_masala.jpg',
  dabeli: '10_dabeli.jpg',
  'dal makhani': '11_dal_makhani.jpg',
  'egg biryani': '12_egg_biryani.jpg',
  'egg fried rice': '13_egg_fried_rice.jpg',
  'fish fry': '14_fish_fry.jpg',
  'fruit custard': '15_fruit_custard.jpg',
  'grilled chicken bowl': '16_grilled_chicken_bowl.jpg',
  'gulab jamun': '17_gulab_jamun.jpg',
  'hyderabadi chicken biryani': '18_hyderabadi_chicken_biryani.jpg',
  'idli sambar': '19_idli_sambar.jpg',
  'jeera rice': '20_jeera_rice.jpg',
  'kadai paneer': '21_kadai_paneer.jpg',
  'kung pao chicken': '22_kung_pao_chicken.jpg',
  'lemon rice': '23_lemon_rice.jpg',
  'masala dosa': '24_masala_dosa.jpg',
  'medu vada': '25_medu_vada.jpg',
  'millet khichdi': '26_millet_khichdi.jpg',
  'mutton biryani': '27_mutton_biryani.jpg',
  'mysore masala dosa': '28_mysore_masala_dosa.jpg',
  'paneer biryani': '29_paneer_biryani.jpg',
  'paneer butter masala': '30_paneer_butter_masala.jpg',
  'paneer tikka salad': '31_paneer_tikka_salad.jpg',
  'pani puri': '32_pani_puri.jpg',
  'pav bhaji': '33_pav_bhaji.jpg',
  'peanut chikki': '34_peanut_chikki.jpg',
  'prawn curry': '35_prawn_curry.jpg',
  'quinoa salad': '36_quinoa_salad.jpg',
  rasmalai: '37_rasmalai.jpg',
  'rava upma': '38_rava_upma.jpg',
  'rogan josh': '39_rogan_josh.jpg',
  'schezwan fried rice': '40_schezwan_fried_rice.jpg',
  'sprouts chaat': '41_sprouts_chaat.jpg',
  'vada pav': '42_vada_pav.jpg',
  'veg dum biryani': '43_veg_dum_biryani.jpg',
  'veg hakka noodles': '44_veg_hakka_noodles.jpg',
  'veg manchurian': '45_veg_manchurian.jpg',
  'veg thali coastal': '46_veg_thali_coastal.jpg',
} as const;

const aliases: Record<string, keyof typeof FOOD_IMAGE_MAP> = {
  'chicken biryani': 'hyderabadi chicken biryani',
  'hyderabadi biryani': 'hyderabadi chicken biryani',
  'dum biryani': 'veg dum biryani',
  biryani: 'veg dum biryani',
  'chicken roll': 'chicken kathi roll',
  'kathi roll': 'chicken kathi roll',
  'mysore dosa': 'mysore masala dosa',
  'dosa': 'masala dosa',
  'idli': 'idli sambar',
  sambar: 'idli sambar',
  'vada': 'medu vada',
  'upma': 'rava upma',
  'fried rice': 'schezwan fried rice',
  noodles: 'veg hakka noodles',
  'hakka noodles': 'veg hakka noodles',
  'manchurian': 'veg manchurian',
  'paneer curry': 'kadai paneer',
  'paneer tikka': 'paneer tikka salad',
  'north indian': 'dal makhani',
  'south indian': 'idli sambar',
  'chinese': 'veg hakka noodles',
  'street food': 'pani puri',
  'chaat': 'bhel puri',
  'seafood': 'prawn curry',
  'dessert': 'gulab jamun',
  'cafe': 'chocolate brownie',
  'thali': 'veg thali coastal',
};

const normalize = (value: string) => value
  .normalize('NFKD')
  .toLowerCase()
  .replace(/[^a-z0-9]+/g, ' ')
  .trim()
  .replace(/\s+(regular|large|special|combo|mini|family pack|serving)$/, '')
  .replace(/\s+/g, ' ');

const imagePath = (file: string) => `/images/foods/${file}`;
export const DEFAULT_FOOD_IMAGE = imagePath(FOOD_IMAGE_MAP['veg thali coastal']);

/** Resolve canonical names, dataset variants, aliases and close food categories. */
export function getFoodImage(dish: string | { name?: string } | null | undefined): string {
  const rawName = typeof dish === 'string' ? dish : dish?.name;
  if (!rawName?.trim()) return DEFAULT_FOOD_IMAGE;
  const name = normalize(rawName);
  const key = (Object.keys(FOOD_IMAGE_MAP) as Array<keyof typeof FOOD_IMAGE_MAP>)
    .find((candidate) => normalize(candidate) === name);
  if (key) return imagePath(FOOD_IMAGE_MAP[key]);
  const alias = aliases[name];
  if (alias) return imagePath(FOOD_IMAGE_MAP[alias]);

  // Handle names like “Chef's Special Hyderabadi Chicken Biryani” without
  // accidentally treating a generic “chicken” or “rice” as an exact dish.
  const candidates = [...(Object.keys(FOOD_IMAGE_MAP) as Array<keyof typeof FOOD_IMAGE_MAP>), ...Object.keys(aliases)]
    .sort((a, b) => b.length - a.length);
  const match = candidates.find((candidate) => name.includes(candidate));
  if (match) {
    const resolved = aliases[match] ?? match as keyof typeof FOOD_IMAGE_MAP;
    return imagePath(FOOD_IMAGE_MAP[resolved]);
  }
  return DEFAULT_FOOD_IMAGE;
}
