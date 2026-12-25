import { mountVueIsland } from "@framework/ui/island";

import Page from "./classe_7_produits.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
