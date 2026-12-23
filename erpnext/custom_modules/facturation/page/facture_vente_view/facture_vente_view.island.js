import { mountVueIsland } from "@framework/ui/island";

import Page from "./facture_vente_view.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
