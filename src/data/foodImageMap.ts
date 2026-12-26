import { CITY_DISH_IMAGE_MAP } from './cityDishImageMap';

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

const normalize = (value: string) => value
  .normalize('NFKD')
  .toLowerCase()
  .replace(/[^a-z0-9]+/g, ' ')
  .trim()
  .replace(/\s+(regular|large|special|combo|mini|family pack|serving)$/, '')
  .replace(/\s+/g, ' ');

const imagePath = (file: string) => `/images/foods/${file}`;

/** Resolve only official dish names; unknown items use the UI's neutral placeholder. */
type DishImageLookup = {
  id?: string;
  dish_id?: string;
  name?: string;
  city?: string;
  restaurant_city?: string;
  image_path?: string | null;
};

export function getFoodImage(
  dish: string | DishImageLookup | null | undefined,
  city?: string,
  dishId?: string,
): string | null {
  const record = typeof dish === 'string' ? undefined : dish;
  const rawName = typeof dish === 'string' ? dish : record?.name;
  if (!rawName?.trim()) return null;
  if (record?.image_path) return record.image_path;
  const id = dishId ?? record?.id ?? record?.dish_id;
  const dishCity = city ?? record?.city ?? record?.restaurant_city;
  if (id && dishCity) {
    const cityImage = CITY_DISH_IMAGE_MAP[`${dishCity.toLowerCase()}:${id}`];
    if (cityImage) return cityImage;
  } else if (id) {
    const matches = Object.entries(CITY_DISH_IMAGE_MAP).filter(([key]) => key.endsWith(`:${id}`));
    if (matches.length === 1) return matches[0][1];
  }
  const name = normalize(rawName);
  const key = (Object.keys(FOOD_IMAGE_MAP) as Array<keyof typeof FOOD_IMAGE_MAP>)
    .find((candidate) => normalize(candidate) === name);
  if (key) return imagePath(FOOD_IMAGE_MAP[key]);
  return null;
}
