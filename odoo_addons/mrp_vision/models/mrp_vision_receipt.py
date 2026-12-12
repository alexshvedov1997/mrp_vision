from odoo import _, api, Command, fields, models
from odoo.exceptions import UserError


class MrpVisionReceipt(models.Model):
    _name = "mrp.vision.receipt"
    _description = "AI Vision Receiving Analysis"
    _order = "create_date desc"

    @api.model
    def _get_default_record_id(self, parameter, model_name):
        value = self.env["ir.config_parameter"].sudo().get_param(parameter)
        try:
            record_id = int(value or 0)
        except (TypeError, ValueError):
            return False
        if not record_id:
            return False
        return self.env[model_name].sudo().browse(record_id).exists().id

    def _default_product_id(self):
        return self._get_default_record_id("mrp_vision.default_product_id", "product.product")

    def _default_picking_type_id(self):
        return self._get_default_record_id("mrp_vision.picking_type_id", "stock.picking.type")

    def _default_company_id(self):
        picking_type_id = self._default_picking_type_id()
        if picking_type_id:
            company = self.env["stock.picking.type"].sudo().browse(picking_type_id).company_id
        else:
            company = self.env.user.company_id or self.env.company
        if not company:
            raise UserError(
                _(
                    "Cannot determine the company for AI Vision Receiving. "
                    "Configure an incoming operation type in Manufacturing Settings."
                )
            )
        return company.id

    name = fields.Char(
        string="Reference",
        required=True,
        readonly=True,
        copy=False,
    )
    state = fields.Selection(
        selection=[
            ("analyzed", "Waiting for Confirmation"),
            ("confirmed", "Confirmed"),
            ("rejected", "Rejected"),
        ],
        default="analyzed",
        required=True,
        readonly=True,
        copy=False,
    )
    company_id = fields.Many2one(
        "res.company",
        string="Company",
        required=True,
        readonly=True,
        default=_default_company_id,
    )
    image = fields.Binary(string="Source Image", attachment=True, required=True, readonly=True)
    image_filename = fields.Char(string="Filename", readonly=True)
    image_mimetype = fields.Char(string="MIME Type", readonly=True)
    caption = fields.Text(string="Caption from Telegram", readonly=True)

    detected_object = fields.Char(string="Detected Object", readonly=True)
    detected_quantity = fields.Float(string="Detected Quantity", readonly=True)
    detected_uom = fields.Char(string="Detected Unit", readonly=True)
    confidence = fields.Float(string="Confidence", readonly=True)
    summary = fields.Text(string="Summary", readonly=True)
    warnings = fields.Text(string="Warnings", readonly=True)
    raw_response = fields.Text(string="Raw Model Response", readonly=True)
    openrouter_model = fields.Char(string="OpenRouter Model", readonly=True)

    product_id = fields.Many2one(
        "product.product",
        string="Product",
        default=_default_product_id,
        domain="[('type', '=', 'consu')]",
        check_company=True,
        copy=False,
        help="Product used on the stock move. Select it before confirming the analysis.",
    )
    receipt_quantity = fields.Float(
        string="Receiving Quantity",
        digits="Product Unit",
        copy=False,
        help="Initially copied from the AI result; it can be corrected before confirmation.",
    )
    product_uom_id = fields.Many2one(
        "uom.uom",
        string="Unit of Measure",
        related="product_id.uom_id",
        readonly=True,
    )
    picking_type_id = fields.Many2one(
        "stock.picking.type",
        string="Operation Type",
        default=_default_picking_type_id,
        check_company=True,
        copy=False,
        help="Incoming operation type used to create the stock picking.",
    )
    picking_id = fields.Many2one(
        "stock.picking",
        string="Stock Picking",
        readonly=True,
        copy=False,
    )
    confirmed_at = fields.Datetime(string="Decision At", readonly=True, copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("name") or vals.get("name") == _("New"):
                reference = self.env["ir.sequence"].sudo().next_by_code("mrp.vision.receipt")
                if not reference:
                    raise UserError(
                        _(
                            "Cannot create an AI Vision Receiving record: the sequence "
                            "'mrp.vision.receipt' is missing. Update the MRP Vision "
                            "Receiving module to load data/ir_sequence.xml."
                        )
                    )
                vals["name"] = reference
        return super().create(vals_list)

    def _create_stock_picking(self):
        self.ensure_one()
        if not self.product_id:
            raise UserError(
                _("Select a product in the analysis or configure a default product before confirming.")
            )
        if self.product_id.type != "consu":
            raise UserError(_("Services cannot be used on a stock picking. Select a goods product."))
        if not self.receipt_quantity or self.receipt_quantity <= 0:
            raise UserError(_("Receiving Quantity must be greater than zero before confirming."))
        if not self.picking_type_id:
            raise UserError(
                _("Select an incoming operation type in the analysis or configure a default one.")
            )
        if self.picking_type_id.code != "incoming":
            raise UserError(_("The selected operation type must be an incoming receipt."))
        if self.picking_type_id.company_id != self.company_id:
            raise UserError(_("The operation type must belong to the same company as the analysis."))

        location_src = self.picking_type_id.default_location_src_id
        location_dest = self.picking_type_id.default_location_dest_id
        if not location_src or not location_dest:
            raise UserError(
                _(
                    "Configure both default source and destination locations "
                    "on operation type '%s'."
                )
                % self.picking_type_id.display_name
            )

        return self.env["stock.picking"].sudo().create(
            {
                "picking_type_id": self.picking_type_id.id,
                "location_id": location_src.id,
                "location_dest_id": location_dest.id,
                "company_id": self.company_id.id,
                "origin": self.name,
                "move_ids": [
                    Command.create(
                        {
                            "product_id": self.product_id.id,
                            "product_uom_qty": self.receipt_quantity,
                            "product_uom": self.product_id.uom_id.id,
                            "location_id": location_src.id,
                            "location_dest_id": location_dest.id,
                            "company_id": self.company_id.id,
                        }
                    )
                ],
            }
        )

    def action_confirm(self):
        for record in self:
            if record.state != "analyzed":
                raise UserError(_("Only an analysis waiting for confirmation can be confirmed."))
            picking = record._create_stock_picking()
            record.write(
                {
                    "state": "confirmed",
                    "confirmed_at": fields.Datetime.now(),
                    "picking_id": picking.id,
                }
            )

    def action_reject(self):
        for record in self:
            if record.state != "analyzed":
                raise UserError(_("Only an analysis waiting for confirmation can be rejected."))
            record.write({"state": "rejected", "confirmed_at": fields.Datetime.now()})
