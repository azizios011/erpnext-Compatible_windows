import { mountVueIsland } from "@framework/ui/island";

import Page from "./facture_achat.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
