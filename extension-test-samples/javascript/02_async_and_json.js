// Case 10 (JavaScript): Missing await on Promise & unsafe JSON.parse
// Test kiểm tra xử lý bất đồng bộ async/await và SyntaxError.

async function fetchOrderTotal(fetchOrderFn, orderId) {
  // Bug 1: thiếu await -> order là Promise chứ không phải object dữ liệu
  const order = fetchOrderFn(orderId);
  return order.items.reduce((acc, item) => acc + item.price, 0);
}

function parseUserPayload(rawJson) {
  // Bug 2: JSON.parse ném SyntaxError nếu rawJson rỗng hoặc là HTML lỗi từ server
  const data = JSON.parse(rawJson);
  return data.userId;
}

module.exports = { fetchOrderTotal, parseUserPayload };
