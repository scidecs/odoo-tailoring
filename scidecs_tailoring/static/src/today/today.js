/** @odoo-module **/
// Written for OWL 2 (Odoo 17 to 19) and OWL 3 (Odoo 20): plain hooks, no static props on OWL 3, "this." in templates.
import * as owl from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";

const reactive = owl.proxy || owl.useState;

export class TailorToday extends owl.Component {
    static template = "scidecs_tailoring.Today";

    setup() {
        this.orm = useService("orm");
        this.actionService = useService("action");
        this.notification = useService("notification");
        this.state = reactive({ data: null, text: "", found: null });
        owl.onWillStart(() => this.load());
        owl.onMounted(() => {
            this.focus();
            this.timer = setInterval(() => {
                if (!document.hidden && !document.querySelector(".modal")) {
                    this.load();
                }
            }, 60000);
        });
        owl.onWillUnmount(() => {
            clearInterval(this.timer);
            clearTimeout(this.wait);
        });
    }

    // A barcode scanner types into the field that has the focus.
    focus() {
        const box = document.querySelector(".o_tailor_today input[type=search]");
        if (box) {
            box.focus();
        }
    }

    async load(branch) {
        const data = this.state.data || {};
        this.state.data = await this.orm.call("tailor.today", "get_data", [branch || data.branch_id || false]);
    }

    pickBranch(ev) {
        this.clear();
        return this.load(parseInt(ev.target.value));
    }

    type(ev) {
        this.state.text = ev.target.value;
        clearTimeout(this.wait);
        this.wait = setTimeout(() => this.find(), 300);
    }

    async key(ev) {
        if (ev.key === "Enter") {
            clearTimeout(this.wait);
            this.state.text = ev.target.value;
            await this.find();
        }
    }

    async find() {
        const text = this.state.text.trim();
        if (text.length < 2) {
            this.state.found = null;
            return;
        }
        const found = await this.orm.call("tailor.today", "find", [text]);
        if (text === this.state.text.trim()) {
            this.state.found = found;
        }
    }

    clear() {
        this.state.text = "";
        this.state.found = null;
        this.focus();
    }

    async run(model, id, method) {
        const action = await this.orm.call(model, method, [[id]]);
        const again = async () => {
            await this.load();
            await this.find();
        };
        if (action && action.type) {
            return this.actionService.doAction(action, { onClose: again });
        }
        return again();
    }

    async task(id, what) {
        const action = await this.orm.call("tailor.today", "task", [id, what]);
        if (action) {
            return this.actionService.doAction(action, { onClose: () => this.load() });
        }
        this.notification.add(what === "done" ? _t("Done. The garment moved on.") : _t("Started."), { type: "success" });
        return this.load();
    }

    newOrder(client, company) {
        const context = client ? { default_client_id: client } : {};
        if (company) {
            context.default_kind = "bulk";
        }
        return this.actionService.doAction({ type: "ir.actions.act_window", name: _t("New Order"), res_model: "tailor.order", views: [[false, "form"]], target: "current", context });
    }

    counterSale() {
        return this.actionService.doAction({
            type: "ir.actions.act_window", name: _t("Counter Sale"), res_model: "tailor.order", views: [[false, "form"]], target: "current", context: { default_kind: "counter" },
        });
    }

    open(model, id) {
        return this.actionService.doAction({ type: "ir.actions.act_window", res_model: model, res_id: id, views: [[false, "form"]], target: "current" });
    }

    async openList(key) {
        return this.actionService.doAction(await this.orm.call("tailor.today", "open_list", [key, this.state.data.branch_id]));
    }

    async starter() {
        await this.orm.call("tailor.today", "load_starter", []);
        this.notification.add(_t("Added. Set your prices next."), { type: "success" });
        return this.actionService.doAction("scidecs_tailoring.action_tailor_garment_type");
    }
}

if (!owl.useProps) {
    TailorToday.props = ["*"];
}

registry.category("actions").add("scidecs_tailoring.today", TailorToday);
