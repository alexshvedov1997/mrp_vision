{
    "name": "MRP Vision Receiving",
    "version": "19.0.1.1.0",
    "category": "Supply Chain/Manufacturing",
    "summary": "Analyze receiving photos with AI and create incoming stock pickings",
    "depends": ["mrp", "stock"],
    "data": [
        "security/ir.model.access.csv",
        "data/ir_sequence.xml",
        "views/mrp_vision_receipt_views.xml",
        "views/res_config_settings_views.xml",
    ],
    "installable": True,
    "application": False,
    "license": "LGPL-3",
}
