from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    mrp_vision_api_key = fields.Char(
        string="n8n API Key",
        config_parameter="mrp_vision.api_key",
        password=True,
        help="Shared secret that n8n must send in the X-API-Key header.",
    )
    openrouter_api_key = fields.Char(
        string="OpenRouter API Key",
        config_parameter="mrp_vision.openrouter_api_key",
        password=True,
        help="Stored in Odoo. Never send this key to Telegram or n8n.",
    )
    openrouter_api_url = fields.Char(
        string="OpenRouter API URL",
        default="https://openrouter.ai/api/v1/chat/completions",
        config_parameter="mrp_vision.openrouter_api_url",
    )
    openrouter_model = fields.Char(
        string="Vision Model",
        default="nvidia/nemotron-3.5-super-vl:free",
        config_parameter="mrp_vision.openrouter_model",
        help="Use the exact OpenRouter model ID, including :free for a free model.",
    )
    mrp_vision_default_product_id = fields.Many2one(
        "product.product",
        string="Default Receiving Product",
        config_parameter="mrp_vision.default_product_id",
        domain="[('type', '=', 'consu')]",
        help="Default product for new analyses; it can be changed on each analysis before confirmation.",
    )
    mrp_vision_picking_type_id = fields.Many2one(
        "stock.picking.type",
        string="Incoming Operation Type",
        config_parameter="mrp_vision.picking_type_id",
        domain="[('code', '=', 'incoming')]",
        help="Operation type that supplies the source and destination locations for new stock pickings.",
    )
