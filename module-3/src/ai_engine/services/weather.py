import math
import re
import unicodedata
from typing import Any

import httpx


class WeatherServiceError(Exception):
    """Weather data could not be retrieved or validated."""


class WeatherService:
    GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
    FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
    TIMEOUT_SECONDS = 8.0
    WEATHER_CODES = {
        0: "trời quang",
        1: "chủ yếu trời quang",
        2: "có mây rải rác",
        3: "nhiều mây",
        45: "sương mù",
        48: "sương mù đóng băng",
        51: "mưa phùn nhẹ",
        53: "mưa phùn vừa",
        55: "mưa phùn dày",
        56: "mưa phùn đóng băng nhẹ",
        57: "mưa phùn đóng băng dày",
        61: "mưa nhẹ",
        63: "mưa vừa",
        65: "mưa to",
        66: "mưa đóng băng nhẹ",
        67: "mưa đóng băng to",
        71: "tuyết nhẹ",
        73: "tuyết vừa",
        75: "tuyết dày",
        77: "mưa tuyết",
        80: "mưa rào nhẹ",
        81: "mưa rào vừa",
        82: "mưa rào mạnh",
        85: "mưa tuyết nhẹ",
        86: "mưa tuyết mạnh",
        95: "dông",
        96: "dông kèm mưa đá nhẹ",
        99: "dông kèm mưa đá mạnh",
    }

    async def current_weather(self, location: str) -> str:
        location = location.strip()
        if not location or len(location) > 100:
            raise WeatherServiceError("Tên thành phố không hợp lệ.")

        try:
            async with httpx.AsyncClient(
                timeout=self.TIMEOUT_SECONDS
            ) as client:
                geocoding_response = await client.get(
                    self.GEOCODING_URL,
                    params={
                        "name": location,
                        "count": 1,
                        "language": "vi",
                        "format": "json",
                    },
                )
                geocoding_response.raise_for_status()
                place = self._find_place(geocoding_response.json())

                forecast_response = await client.get(
                    self.FORECAST_URL,
                    params={
                        "latitude": place["latitude"],
                        "longitude": place["longitude"],
                        "current": (
                            "temperature_2m,relative_humidity_2m,"
                            "apparent_temperature,precipitation,weather_code,"
                            "wind_speed_10m"
                        ),
                        "daily": "temperature_2m_max,temperature_2m_min",
                        "forecast_days": 1,
                        "timezone": "auto",
                    },
                )
                forecast_response.raise_for_status()
                forecast = forecast_response.json()
        except WeatherServiceError:
            raise
        except httpx.TimeoutException as exc:
            raise WeatherServiceError(
                "Dịch vụ thời tiết phản hồi quá chậm."
            ) from exc
        except httpx.HTTPStatusError as exc:
            raise WeatherServiceError(
                "Dịch vụ thời tiết hiện không khả dụng "
                f"(HTTP {exc.response.status_code})."
            ) from exc
        except httpx.RequestError as exc:
            raise WeatherServiceError(
                "Không thể kết nối tới dịch vụ thời tiết."
            ) from exc
        except (ValueError, TypeError) as exc:
            raise WeatherServiceError(
                "Dữ liệu trả về từ dịch vụ thời tiết không hợp lệ."
            ) from exc

        return self._format_forecast(place, forecast)

    @staticmethod
    def _find_place(payload: Any) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise WeatherServiceError("Dữ liệu tìm kiếm địa điểm không hợp lệ.")

        results = payload.get("results")
        if not isinstance(results, list) or not results:
            raise WeatherServiceError(
                "Không tìm thấy thành phố đó. Hãy thử nhập tên thành phố "
                "hoặc quốc gia cụ thể hơn."
            )

        place = results[0]
        if (
            not isinstance(place, dict)
            or not isinstance(place.get("name"), str)
            or not WeatherService._is_number(place.get("latitude"))
            or not WeatherService._is_number(place.get("longitude"))
        ):
            raise WeatherServiceError(
                "Dữ liệu địa điểm từ dịch vụ thời tiết không hợp lệ."
            )

        return place

    @staticmethod
    def _is_number(value: Any) -> bool:
        return (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(value)
        )

    @classmethod
    def _format_forecast(
        cls,
        place: dict[str, Any],
        forecast: Any,
    ) -> str:
        if not isinstance(forecast, dict):
            raise WeatherServiceError("Dữ liệu dự báo thời tiết không hợp lệ.")

        current = forecast.get("current")
        if not isinstance(current, dict):
            raise WeatherServiceError(
                "Dịch vụ thời tiết không trả về tình trạng hiện tại."
            )

        temperature = current.get("temperature_2m")
        code = current.get("weather_code")
        observed_at = current.get("time")
        if (
            not cls._is_number(temperature)
            or not isinstance(code, int)
            or not isinstance(observed_at, str)
        ):
            raise WeatherServiceError(
                "Dữ liệu thời tiết hiện tại không đầy đủ."
            )

        place_parts = [place["name"]]
        for field in ("admin1", "country"):
            part = place.get(field)
            if isinstance(part, str) and part and part not in place_parts:
                place_parts.append(part)

        description = cls.WEATHER_CODES.get(code, "chưa xác định")
        details = [
            f"Nhiệt độ {temperature:g}°C",
            f"cảm giác như {cls._measurement(current, 'apparent_temperature', '°C')}",
            f"độ ẩm {cls._measurement(current, 'relative_humidity_2m', '%')}",
            f"gió {cls._measurement(current, 'wind_speed_10m', ' km/h')}",
            f"lượng mưa {cls._measurement(current, 'precipitation', ' mm')}",
        ]
        daily = forecast.get("daily")
        if isinstance(daily, dict):
            high = cls._first_number(daily.get("temperature_2m_max"))
            low = cls._first_number(daily.get("temperature_2m_min"))
            if high is not None and low is not None:
                details.append(f"hôm nay {low:g}–{high:g}°C")

        return (
            f"Thời tiết hiện tại tại {', '.join(place_parts)} "
            f"(cập nhật {observed_at}, giờ địa phương): {description}. "
            f"{'; '.join(details)}. Nguồn: Open-Meteo."
        )

    @classmethod
    def _measurement(
        cls,
        values: dict[str, Any],
        key: str,
        unit: str,
    ) -> str:
        value = values.get(key)
        if not cls._is_number(value):
            return f"không có dữ liệu{unit}"
        return f"{value:g}{unit}"

    @classmethod
    def _first_number(cls, values: Any) -> float | int | None:
        if isinstance(values, list) and values and cls._is_number(values[0]):
            return values[0]
        return None


_WEATHER_TERMS = re.compile(
    r"\b(hom nay|ngay mai|hien tai|bay gio|today|tomorrow|now|"
    r"the nao|nhu the nao|ra sao|cho minh biet|cho toi biet|nay|"
    r"what|how|is|like)\b"
)


def extract_weather_location(message: str) -> str | None:
    normalized = unicodedata.normalize("NFD", message.casefold())
    normalized = "".join(
        character
        for character in normalized
        if unicodedata.category(character) != "Mn"
    ).replace("đ", "d")
    normalized = re.sub(r"[^\w\s]", " ", normalized)
    normalized = " ".join(normalized.split())
    normalized = re.sub(
        r"\b(thoi tiet|weather|forecast|du bao thoi tiet)\b",
        " ",
        normalized,
    )
    location = _WEATHER_TERMS.sub(" ", normalized)
    location = " ".join(location.split()).strip()
    location = re.sub(
        r"^(toi|minh|em|anh|chi|ban|chung toi|gia dinh toi)\s+o\s+",
        "",
        location,
    )
    location = re.sub(r"^(o|tai|in|for|at)\s+", "", location)
    location = re.sub(r"^(tp|thanh pho)\s+", "", location)
    location = re.sub(r"^(la|nay)\s+", "", location)
    return location[:100] or None
