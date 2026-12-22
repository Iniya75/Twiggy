-- Phase 3: indexes for catalogue search and menus. Additive; no data is changed.
-- Restaurant filter: city + availability + rating.
CREATE INDEX idx_restaurants_city_open_rating ON restaurants (city_search, is_open, rating);

-- Dish filter per restaurant. Covers veg_type, jain, spice, price and prep time, so a
-- filtered search or menu can be answered from the index (allergens is JSON and is not).
CREATE INDEX idx_dishes_restaurant_filter
    ON dishes (restaurant_id, veg_type, jain_friendly, spice_level, price, prep_minutes);
