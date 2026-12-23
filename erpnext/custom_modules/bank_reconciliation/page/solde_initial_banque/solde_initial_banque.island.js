import { mountVueIsland } from "@framework/ui/island";

import Page from "./solde_initial_banque.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
