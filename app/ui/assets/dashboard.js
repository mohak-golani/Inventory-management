const byId = (id) => document.getElementById(id);

const user = byId("user");
const refresh = byId("refresh");
const fields = byId("action-fields");
const action = byId("action");
const order = byId("order");
const orderedQty = byId("ordered-qty");
const quantity = byId("quantity");
const feedback = byId("action-feedback");
const actionResult = byId("action-result");
const replayBalances = byId("replay-balances");

const tokens = {
  sales1: "demo-sales-token",
  warehouse1: "demo-warehouse-token",
};
const actionLabels = {
  "create-reserve": "Create order and reserve",
  reserve: "Reserve stock",
  dispatch: "Dispatch stock",
  cancel: "Cancel units",
};
const resultLabels = {
  requested: "requested", reserved: "reserved", unfulfilled: "unfulfilled",
  dispatched: "dispatched", cancelled: "cancelled", released: "released from reservation",
  ordered_qty: "ordered",
};

let stock;
let orders = [];

function creatingOrder() {
  return action.value === "create-reserve";
}

async function api(path, body) {
  const headers = { Authorization: "Bearer " + tokens[user.value] };
  const options = { headers };
  if (body) {
    headers["Content-Type"] = "application/json";
    options.method = "POST";
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  const contentType = response.headers.get("content-type") || "";
  const reply = contentType.includes("application/json") ? await response.json() : null;
  if (!response.ok) {
    const error = new Error(reply?.error
      ? reply.error.message + " (" + reply.error.code + ")"
      : "The server returned HTTP " + response.status + ".");
    error.rejected = response.status < 500 && Boolean(reply?.error);
    throw error;
  }
  return reply;
}

function rowWithCells(values) {
  const row = document.createElement("tr");
  for (const value of values) {
    const cell = document.createElement("td");
    if (value instanceof Node) {
      cell.append(value);
    } else {
      cell.textContent = value;
    }
    row.append(cell);
  }
  return row;
}

function updateOrderContext() {
  const selected = orders.find((item) => item.order_id === order.value);
  let hint = "Enter whole units.";
  if (action.value === "cancel") {
    hint = "Leave blank to cancel all remaining undispatched units.";
  } else if (creatingOrder()) {
    hint = stock ? stock.available + " units available to reserve now." : "Enter units to reserve now.";
  } else if (selected && action.value === "reserve") {
    hint = selected.open_unreserved + " open on this order · " + stock.available + " available in stock.";
  } else if (selected && action.value === "dispatch") {
    hint = selected.active_reserved + " units reserved on this order.";
  }
  byId("quantity-help").textContent = hint;
  for (const row of byId("orders").rows) {
    const selectedRow = !creatingOrder() && row.dataset.order === order.value;
    row.classList.toggle("selected", selectedRow);
    row.querySelector("button").setAttribute("aria-pressed", String(selectedRow));
  }
}

function showOrders() {
  const previous = order.value;
  const placeholder = new Option("Select an order", "", true, true);
  placeholder.disabled = true;
  order.replaceChildren(placeholder, ...orders.map((item) => new Option(item.order_id, item.order_id)));
  if (orders.some((item) => item.order_id === previous)) {
    order.value = previous;
  }
  const rows = orders.map((item) => {
    const pick = document.createElement("button");
    pick.type = "button";
    pick.className = "order-pick";
    pick.textContent = item.order_id;
    pick.addEventListener("click", () => {
      if (fields.disabled) return;
      if (creatingOrder()) {
        action.value = "reserve";
        updateActionFields();
      }
      order.value = item.order_id;
      updateOrderContext();
      order.focus();
    });
    const row = rowWithCells([
      pick, item.ordered_qty, item.active_reserved, item.dispatched, item.cancelled, item.open_unreserved,
    ]);
    row.dataset.order = item.order_id;
    return row;
  });
  byId("orders").replaceChildren(...rows);
  updateOrderContext();
}

function showAudit(entries) {
  const rows = [...entries].reverse().map((item) => rowWithCells([
    item.request_id, actionLabels[item.action], item.order_id, item.quantity, item.actor_id,
    item.on_hand_after, item.reserved_after, item.ts.replace("T", " ").replace("Z", ""),
  ]));
  byId("audit").replaceChildren(...rows);
  byId("audit-table").hidden = !rows.length;
  byId("audit-empty").hidden = Boolean(rows.length);
}

async function refreshData() {
  user.disabled = refresh.disabled = fields.disabled = true;
  const status = byId("data-status");
  try {
    const [stockReply, ordersReply, auditReply] = await Promise.all([
      api("/stock"), api("/orders"), api("/audit"),
    ]);
    stock = stockReply.stock;
    orders = ordersReply.orders;
    for (const card of byId("stock").querySelectorAll("[data-stock]")) {
      card.textContent = stock[card.dataset.stock];
    }
    showOrders();
    showAudit(auditReply.audit_log);
    status.hidden = true;
  } catch (error) {
    status.textContent = "Could not refresh stock and orders. " + error.message;
    status.hidden = false;
  } finally {
    user.disabled = refresh.disabled = false;
    fields.disabled = stock === undefined;
  }
}

function updateActionFields() {
  const creating = creatingOrder();
  quantity.value = "";
  byId("existing-order").hidden = order.disabled = creating;
  byId("order-total").hidden = orderedQty.disabled = !creating;
  quantity.required = action.value !== "cancel";
  byId("quantity-label").textContent = creating ? "Units to reserve now" : "Quantity";
  byId("submit-action").textContent = actionLabels[action.value];
  byId("id-help").textContent = creating
    ? "Order and request IDs are assigned when the reservation is accepted."
    : "A request ID is assigned when the action is accepted.";
  updateOrderContext();
}

function updateRole() {
  const sales = user.value === "sales1";
  const actions = sales ? ["reserve", "create-reserve", "cancel"] : ["dispatch"];
  action.replaceChildren(...actions.map((name) => new Option(actionLabels[name], name)));
  byId("role-help").textContent = sales
    ? "Create an order with a reservation, or act on an existing order."
    : "Warehouse can dispatch units reserved on an order.";
  feedback.hidden = true;
  updateActionFields();
}

function showFeedback(text, error = false) {
  byId("action-status").textContent = text;
  feedback.classList.toggle("error", error);
  feedback.hidden = false;
  actionResult.hidden = true;
  replayBalances.hidden = true;
  replayBalances.open = false;
}

function showResult(reply) {
  const outcome = reply.replayed ? "Original result replayed" : "Action accepted";
  showFeedback(reply.request_id + " · " + reply.balances.order.order_id + " · " + outcome);
  actionResult.textContent = Object.entries(reply.result)
    .filter(([name]) => name in resultLabels)
    .map(([name, amount]) => amount + " " + resultLabels[name])
    .join(" · ");
  actionResult.hidden = false;
  if (reply.replayed) {
    replayBalances.querySelector("pre").textContent = JSON.stringify({
      original: reply.balances, current: reply.current_balances,
    }, null, 2);
    replayBalances.hidden = false;
  }
}

byId("order-action").addEventListener("submit", async (event) => {
  event.preventDefault();
  const creating = creatingOrder();
  const body = { action: creating ? "reserve" : action.value };
  if (creating) {
    body.ordered_qty = orderedQty.valueAsNumber;
  } else {
    body.order_id = order.value;
  }
  if (quantity.value !== "") body.quantity = quantity.valueAsNumber;

  user.disabled = refresh.disabled = fields.disabled = true;
  showFeedback("Submitting action…");
  const pendingKey = "stock-action:" + JSON.stringify([user.value, body]);
  try {
    body.client_key = sessionStorage.getItem(pendingKey) || crypto.randomUUID();
    sessionStorage.setItem(pendingKey, body.client_key);
    const reply = await api("/ui/actions", body);
    sessionStorage.removeItem(pendingKey);
    showResult(reply);
    quantity.value = "";
    if (creating) orderedQty.value = "";
  } catch (error) {
    if (error.rejected) {
      sessionStorage.removeItem(pendingKey);
      showFeedback(error.message, true);
    } else {
      showFeedback("No confirmation received. Submit the same action to check its result. " + error.message, true);
    }
  }
  await refreshData();
});

action.addEventListener("change", updateActionFields);
order.addEventListener("change", updateOrderContext);
user.addEventListener("change", updateRole);
refresh.addEventListener("click", refreshData);
updateRole();
refreshData();
