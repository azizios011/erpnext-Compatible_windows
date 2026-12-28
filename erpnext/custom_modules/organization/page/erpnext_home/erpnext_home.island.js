import { mountVueIsland } from "@framework/ui/island";

import Page from "./erpnext_home.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
