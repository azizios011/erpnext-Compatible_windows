import { mountVueIsland } from "@framework/ui/island";

import Page from "./lettre_de_change_view.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
