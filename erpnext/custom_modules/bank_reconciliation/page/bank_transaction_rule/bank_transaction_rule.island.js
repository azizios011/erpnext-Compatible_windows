import { mountVueIsland } from "@framework/ui/island";

import Page from "./bank_transaction_rule.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
