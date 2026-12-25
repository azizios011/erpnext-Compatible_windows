import { mountVueIsland } from "@framework/ui/island";

import Page from "./classe_2_immobilisations.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
