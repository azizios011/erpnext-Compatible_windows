import { mountVueIsland } from "@framework/ui/island";

import Page from "./rs_achat_view.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
