import base64
import binascii
import hmac
import json
import logging
import mimetypes
import re

import requests

from odoo import http
from odoo.exceptions import UserError
from odoo.http import Response, request

_logger = logging.getLogger(__name__)

MAX_IMAGE_BYTES = 10 * 1024 * 1024
ALLOWED_MIMETYPES = {"image/jpeg", "image/png", "image/webp"}
DEFAULT_OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_OPENROUTER_MODEL = "nvidia/nemotron-3.5-super-vl:free"

VISION_PROMPT = """Ты анализируешь фотографию приёмки на складе.
Определи основной подсчитываемый объект и оцени его количество.
Верни ТОЛЬКО один корректный JSON-объект со следующей схемой:
{
  "object_type": "logs | boxes | pallets | other | unknown",
  "quantity": 0,
  "unit": "шт.",
  "confidence": 0.0,
  "summary": "краткое понятное описание на русском языке",
  "warnings": ["неопределённость или проблема видимости на русском языке"]
}
Правила:
- quantity должно быть неотрицательным числом или null, если оценить количество нельзя;
- confidence должно быть от 0 до 1;
- не выдумывай объекты, которых не видно;
- указывай перекрытия, размытие и неопределённость в warnings;
- summary и warnings пиши только на русском языке, без английских фраз;
- unit указывай по-русски; для штучных объектов используй "шт.", а не "pcs";
- не используй Markdown или любой текст за пределами JSON-объекта.
"""


class AiReceivingController(http.Controller):
    def _json_response(self, payload, status=200):
        return Response(
            json.dumps(payload, ensure_ascii=False),
            status=status,
            content_type="application/json",
        )

    def _error(self, status, message):
        return self._json_response({"success": False, "error": message}, status=status)

    def _record_url(self, record):
        params = request.env["ir.config_parameter"].sudo()
        base_url = (params.get_param("web.base.url", default="") or "").strip()
        if not base_url:
            base_url = request.httprequest.host_url or ""
        base_url = base_url.rstrip("/")
        return (
            f"{base_url}/web#id={record.id}"
            f"&model={record._name}&view_type=form"
        )

    def _payload(self):
        payload = request.httprequest.get_json(silent=True)
        if not isinstance(payload, dict):
            raise ValueError("Expected a JSON object with Content-Type: application/json")
        return payload

    def _is_authorized(self):
        params = request.env["ir.config_parameter"].sudo()
        expected = (params.get_param("mrp_vision.api_key", default="") or "").strip()
        provided = (request.httprequest.headers.get("X-API-Key", "") or "").strip()
        return bool(expected and provided and hmac.compare_digest(expected, provided))

    def _call_openrouter(self, image_base64, mimetype, caption):
        params = request.env["ir.config_parameter"].sudo()
        api_key = params.get_param("mrp_vision.openrouter_api_key", default="")
        api_url = params.get_param("mrp_vision.openrouter_api_url", default="") or DEFAULT_OPENROUTER_URL
        model = params.get_param("mrp_vision.openrouter_model", default="") or DEFAULT_OPENROUTER_MODEL
        if not api_key:
            raise ValueError("OpenRouter API Key is not configured in Manufacturing Settings")

        prompt = VISION_PROMPT
        if caption:
            prompt += "\nUser caption for additional context:\n" + caption

        response = requests.post(
            api_url,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": model,
                "provider": {
                    "order": ["google-vertex/global"],
                    "allow_fallbacks": False,
                },
                "reasoning": {
                    "effort": "low",
                },
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {
                                "type": "image_url",
                                "image_url": {
                                    "url": f"data:{mimetype};base64,{image_base64}",
                                },
                            },
                        ],
                    }
                ],
                "temperature": 0,
                "max_tokens": 1000,
            },
            timeout=90,
        )
        response.raise_for_status()
        response_payload = response.json()
        content = response_payload["choices"][0]["message"]["content"]
        if isinstance(content, list):
            content = "".join(
                part.get("text", "") for part in content if isinstance(part, dict)
            )
        if not isinstance(content, str) or not content.strip():
            raise ValueError("OpenRouter returned an empty response")
        return content, model

    def _parse_vision_content(self, content):
        cleaned = re.sub(r"^\s*```(?:json)?\s*", "", content, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```\s*$", "", cleaned)
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("Vision model did not return a JSON object")
        parsed = json.loads(cleaned[start : end + 1])
        if not isinstance(parsed, dict):
            raise ValueError("Vision model JSON must be an object")

        try:
            quantity = float(parsed.get("quantity")) if parsed.get("quantity") is not None else None
            if quantity is not None and quantity < 0:
                quantity = None
        except (TypeError, ValueError):
            quantity = None

        try:
            confidence = float(parsed.get("confidence")) if parsed.get("confidence") is not None else None
            if confidence is not None:
                confidence = min(max(confidence, 0.0), 1.0)
        except (TypeError, ValueError):
            confidence = None

        warnings = parsed.get("warnings") or []
        if isinstance(warnings, str):
            warnings = [warnings]
        if not isinstance(warnings, list):
            warnings = [str(warnings)]
        warnings = [str(item)[:1000] for item in warnings]

        object_type = str(parsed.get("object_type") or "unknown")[:255]
        unit = str(parsed.get("unit") or "шт.").strip()[:50]
        unit = {
            "pc": "шт.",
            "pcs": "шт.",
            "pcs.": "шт.",
            "piece": "шт.",
            "pieces": "шт.",
        }.get(unit.casefold(), unit)
        summary = str(parsed.get("summary") or "").strip()
        if not summary:
            object_labels = {
                "logs": "брёвна",
                "boxes": "коробки",
                "pallets": "паллеты",
                "other": "другие объекты",
                "unknown": "объект не распознан",
            }
            quantity_label = "не определено" if quantity is None else f"{quantity:g}"
            object_label = object_labels.get(object_type, object_type)
            summary = f"{object_label}: {quantity_label} {unit}".strip()

        return {
            "object_type": object_type,
            "quantity": quantity,
            "unit": unit,
            "confidence": confidence,
            "summary": summary[:4000],
            "warnings": warnings,
        }

    @http.route(
        "/ai_receiving/analyze",
        type="http",
        auth="none",
        methods=["POST"],
        csrf=False,
    )
    def analyze(self, **_kwargs):
        if not self._is_authorized():
            return self._error(401, "Invalid or missing X-API-Key")

        try:
            payload = self._payload()
        except ValueError as exc:
            return self._error(400, str(exc))

        image_base64 = payload.get("image_base64")
        if not isinstance(image_base64, str) or not image_base64.strip():
            return self._error(400, "image_base64 is required")
        image_base64 = image_base64.strip()

        data_url_mimetype = None
        if image_base64.startswith("data:") and ";base64," in image_base64:
            header, image_base64 = image_base64.split(",", 1)
            data_url_mimetype = header[5:].split(";", 1)[0]

        filename = str(payload.get("filename") or "telegram-photo.jpg")[:255]
        mimetype = (
            payload.get("mimetype")
            or data_url_mimetype
            or mimetypes.guess_type(filename)[0]
            or "image/jpeg"
        ).lower()
        if mimetype not in ALLOWED_MIMETYPES:
            return self._error(415, "Only JPEG, PNG and WebP images are supported")

        try:
            image_bytes = base64.b64decode(image_base64, validate=True)
        except (binascii.Error, ValueError):
            return self._error(400, "image_base64 is not valid base64")
        if not image_bytes:
            return self._error(400, "The decoded image is empty")
        if len(image_bytes) > MAX_IMAGE_BYTES:
            return self._error(413, "The decoded image exceeds the 10 MB limit")

        caption = str(payload.get("caption") or "")[:2000]
        try:
            content, model = self._call_openrouter(image_base64, mimetype, caption)
            result = self._parse_vision_content(content)
        except requests.RequestException as exc:
            _logger.warning("OpenRouter request failed: %s", exc)
            return self._error(502, f"OpenRouter request failed: {str(exc)[:500]}")
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            _logger.warning("Invalid OpenRouter response: %s", exc)
            return self._error(502, f"Invalid OpenRouter response: {str(exc)[:500]}")

        try:
            receipt = request.env["mrp.vision.receipt"].sudo().create(
                {
                    "image": image_base64,
                    "image_filename": filename,
                    "image_mimetype": mimetype,
                    "caption": caption,
                    "detected_object": result["object_type"],
                    "detected_quantity": result["quantity"],
                    "detected_uom": result["unit"],
                    "confidence": result["confidence"],
                    "summary": result["summary"],
                    "warnings": "\n".join(result["warnings"]),
                    "raw_response": content,
                    "openrouter_model": model,
                    "receipt_quantity": result["quantity"],
                }
            )
        except UserError as exc:
            return self._error(422, str(exc))
        except Exception:
            _logger.exception("Could not save the MRP Vision analysis")
            return self._error(500, "The analysis succeeded but could not be saved in Odoo")

        return self._json_response(
            {
                "success": True,
                "draft_id": receipt.id,
                "reference": receipt.name,
                "record_url": self._record_url(receipt),
                "summary": receipt.summary,
                "state": receipt.state,
                "result": result,
            }
        )

    @http.route(
        "/ai_receiving/confirm",
        type="http",
        auth="none",
        methods=["POST"],
        csrf=False,
    )
    def confirm(self, **_kwargs):
        if not self._is_authorized():
            return self._error(401, "Invalid or missing X-API-Key")

        try:
            payload = self._payload()
            draft_id = int(payload.get("draft_id"))
        except (ValueError, TypeError):
            return self._error(400, "A valid integer draft_id is required")

        approved = payload.get("approved")
        if not isinstance(approved, bool):
            return self._error(400, "approved must be true or false")

        receipt = request.env["mrp.vision.receipt"].sudo().browse(draft_id)
        if not receipt.exists():
            return self._error(404, "Analysis not found")
        if receipt.state != "analyzed":
            return self._error(409, "This analysis has already been processed")

        try:
            with request.env.cr.savepoint():
                if approved:
                    receipt.action_confirm()
                else:
                    receipt.action_reject()
        except UserError as exc:
            return self._error(422, str(exc))
        except Exception:
            _logger.exception("Could not update MRP Vision analysis %s", draft_id)
            return self._error(500, "Could not save the confirmation decision")

        picking = receipt.picking_id
        return self._json_response(
            {
                "success": True,
                "draft_id": receipt.id,
                "reference": receipt.name,
                "record_url": self._record_url(receipt),
                "state": receipt.state,
                "summary": receipt.summary,
                "picking_id": picking.id or None,
                "picking_reference": picking.name or None,
                "picking_record_url": self._record_url(picking) if picking else None,
            }
        )
