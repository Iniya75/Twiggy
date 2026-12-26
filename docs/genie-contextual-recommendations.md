# Genie contextual food recommendations

Genie can combine catalogue filters with the user's local meal period and current weather. Contextual results come from the existing authenticated `search_dishes` catalogue path; time and weather only filter/rank actual returned dishes. Dietary profile and allergen checks, price limits, category, spice constraints, restaurant and city rules remain applied by the existing recommendation code.

## Time and location

The application currently serves Indian cities, so the server uses the IANA timezone `Asia/Kolkata` for local time and for the weather request. `what should I eat now` is resolved against that local time. An explicit meal request such as breakfast or tonight takes precedence over the inferred current period.

Weather uses the user's default delivery address coordinates only when those coordinates were recorded as confirmed geolocation. Otherwise Genie uses the configured city centre and labels the result as city-level. Unsupported or unknown cities do not cause a guessed location to be sent to the provider.

## Weather provider and configuration

The default provider is the Open-Meteo current forecast endpoint. It returns current temperature, apparent temperature, precipitation and weather code, which Genie converts to broad rainy, hot, cold or mild filtering context. Open-Meteo's endpoint and current-condition fields are documented at [open-meteo.com/en/docs](https://open-meteo.com/en/docs).

Configuration:

- `OPEN_METEO_FORECAST_URL` optionally selects the provider endpoint.
- `OPEN_METEO_API_KEY` optionally supplies a credential as the `apikey` query parameter, for deployments using an endpoint that requires one.
- `WEATHER_CACHE_TTL_SECONDS` controls the in-process cache (default 600 seconds; zero disables caching).
- `WEATHER_TIMEOUT_SECONDS` controls request timeout (default 4 seconds).

Review Open-Meteo's current commercial terms and use a licensed customer endpoint/key where required by the deployment's usage. The public endpoint does not require an API key. Do not place credentials in source code.

Weather is optional. A timeout, malformed provider response, unsupported city or missing location produces an unavailable signal; ordinary ordering and catalogue recommendations remain available. Genie never substitutes fabricated current weather. User-provided conditions such as “it's raining” can still act as a stated preference without being presented as provider-verified weather.

## LangGraph integration

`recommend_contextual_dishes` is a reusable Genie tool. It obtains weather only when the request needs it, combines that signal with parsed time and user filters, calls the existing catalogue search and stores the real results as conversation candidates. The existing recommendation follow-up and add-to-cart flows can use those saved dish IDs. `get_local_weather` is also available for direct weather-context retrieval.
