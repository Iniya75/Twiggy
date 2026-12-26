import { RESTAURANT_CITY_IMAGE_MAP } from './restaurantCityImageMap';

export type RestaurantImageSource = {
  id: string;
  name: string;
  city?: string | null;
  cuisine?: string | null;
};

export const RESTAURANT_IMAGE_MAP = RESTAURANT_CITY_IMAGE_MAP;

export function getRestaurantImage(restaurant: RestaurantImageSource): string | null {
  if (!restaurant.city) return null;
  return RESTAURANT_IMAGE_MAP[`${restaurant.city.toLowerCase()}:${restaurant.id}`] ?? null;
}
