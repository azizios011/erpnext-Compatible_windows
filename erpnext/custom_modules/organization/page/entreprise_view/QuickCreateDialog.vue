<script setup>
import { ref, watch } from "vue";
import { Button, Dialog, FormControl } from "frappe-ui";

const frappe = window.frappe;
const __ = window.__;

const props = defineProps({
	open: { type: Boolean, default: false },
	doctype: { type: String, default: "" },
	fieldname: { type: String, default: "" },
	initialQuery: { type: String, default: "" },
});
const emit = defineEmits(["update:open", "created"]);

const dialog_open = ref(props.open);
const fields = ref([]);
const values = ref({});
const loading = ref(false);
const saving = ref(false);
const can_create = ref(true);
const error_msg = ref("");

watch(
	() => props.open,
	async (val) => {
		dialog_open.value = val;
		if (val && props.doctype) {
			await load_fields();
		}
	}
);
watch(dialog_open, (val) => emit("update:open", val));

async function load_fields() {
	loading.value = true;
	error_msg.value = "";
	fields.value = [];
	values.value = {};
	can_create.value = true;
	try {
		const res = await frappe.xcall(
			"erpnext.custom_modules.organization.form_draft.get_quick_create_fields",
			{ doctype: props.doctype }
		);
		can_create.value = Boolean(res?.can_create);
		fields.value = res?.fields || [];

		const next = {};
		const q = (props.initialQuery || "").trim();
		fields.value.forEach((f, idx) => {
			if (f.default !== undefined && f.default !== "") {
				next[f.fieldname] = f.default;
			} else if (f.fieldtype === "Check") {
				next[f.fieldname] = 0;
			} else {
				next[f.fieldname] = "";
			}
			// Pre-fill the primary name/label field with what the user typed
			if (q && (f.fieldname === "libelle" || f.fieldname.endsWith("_name") || (idx === 0 && f.fieldtype === "Data"))) {
				if (!next[f.fieldname]) next[f.fieldname] = q;
			}
		});
		values.value = next;
	} catch (e) {
		error_msg.value = e?.message || __("Impossible de charger le formulaire rapide.");
	} finally {
		loading.value = false;
	}
}

function select_options(field) {
	return String(field.options || "")
		.split("\n")
		.filter(Boolean)
		.map((opt) => ({ label: opt, value: opt }));
}

function control_type(fieldtype) {
	if (fieldtype === "Select") return "select";
	if (["Int", "Float", "Currency", "Percent"].includes(fieldtype)) return "number";
	if (fieldtype === "Small Text") return "textarea";
	if (fieldtype === "Date") return "date";
	return "text";
}

function extract_server_error(err) {
	const body = err?.responseJSON || err;
	if (body?._server_messages) {
		try {
			const msgs = typeof body._server_messages === "string" ? JSON.parse(body._server_messages) : body._server_messages;
			if (Array.isArray(msgs) && msgs.length) {
				const first = typeof msgs[0] === "string" ? JSON.parse(msgs[0]) : msgs[0];
				if (first?.message) return String(first.message).replace(/<[^>]*>/g, "");
			}
		} catch (_e) {
			// fallback
		}
	}
	return body?.message || err?.message || __("Impossible de créer l'enregistrement.");
}

async function submit() {
	error_msg.value = "";
	const missing = fields.value.filter(
		(f) => f.reqd && (values.value[f.fieldname] === "" || values.value[f.fieldname] == null)
	);
	if (missing.length) {
		error_msg.value = __("Champs obligatoires : {0}", [missing.map((f) => f.label).join(", ")]);
		return;
	}

	saving.value = true;
	try {
		const payload = { doctype: props.doctype, ...values.value };
		const res = await frappe.call({
			method: "frappe.client.insert",
			args: { doc: payload },
		});
		const created = res?.message;
		if (created?.name) {
			frappe.show_alert({
				message: __("{0} créé : {1}", [__(props.doctype), created.name]),
				indicator: "green",
			});
			emit("created", {
				doctype: props.doctype,
				fieldname: props.fieldname,
				doc: created,
			});
			dialog_open.value = false;
		}
	} catch (e) {
		error_msg.value = extract_server_error(e);
	} finally {
		saving.value = false;
	}
}
</script>

<template>
	<Dialog v-model="dialog_open" :options="{ title: __('Nouveau {0}', [__(doctype)]), size: 'sm' }">
		<template #body-content>
			<div v-if="loading" class="py-6 text-center text-p-sm text-ink-gray-5">
				{{ __("Chargement...") }}
			</div>
			<div v-else-if="!can_create" class="rounded border border-surface-amber-3 bg-surface-amber-1 p-3 text-p-sm text-ink-amber-7">
				{{ __("Vous n'avez pas la permission de créer un enregistrement {0}.", [__(doctype)]) }}
			</div>
			<div v-else class="space-y-3">
				<div
					v-if="error_msg"
					class="rounded border border-surface-red-3 bg-surface-red-1 px-3 py-2 text-xs text-ink-red-6"
				>
					{{ error_msg }}
				</div>

				<div v-for="field in fields" :key="field.fieldname">
					<label
						v-if="field.fieldtype === 'Check'"
						class="inline-flex cursor-pointer items-center gap-2 text-p-sm text-ink-gray-7"
					>
						<input
							type="checkbox"
							:checked="Boolean(values[field.fieldname])"
							@change="values[field.fieldname] = $event.target.checked ? 1 : 0"
						/>
						{{ field.label }}
					</label>
					<FormControl
						v-else-if="field.fieldtype === 'Select'"
						v-model="values[field.fieldname]"
						type="select"
						:label="field.label + (field.reqd ? ' *' : '')"
						:options="select_options(field)"
					/>
					<FormControl
						v-else
						v-model="values[field.fieldname]"
						:type="control_type(field.fieldtype)"
						:label="field.label + (field.reqd ? ' *' : '')"
					/>
				</div>
			</div>
		</template>
		<template #actions>
			<Button variant="subtle" :label="__('Annuler')" @click="dialog_open = false" />
			<Button
				v-if="can_create && !loading"
				variant="solid"
				:loading="saving"
				:label="__('Créer et sélectionner')"
				@click="submit"
			/>
		</template>
	</Dialog>
</template>
