// Case 9 (JavaScript): Off-by-one loop (undefined -> NaN) & TypeError on null/undefined
// Test JS AST + trích dẫn RAG javascript-debugging.md.

function calcAverage(items) {
  let sum = 0;
  // Bug 1: i <= items.length đọc items[items.length] -> undefined -> sum thành NaN
  for (let i = 0; i <= items.length; i++) {
    sum += items[i];
  }
  return sum / items.length;
}

function getCustomerCity(order) {
  // Bug 2: TypeError nếu order hoặc order.customer hoặc order.customer.address bị undefined/null
  return order.customer.address.city.toUpperCase();
}

module.exports = { calcAverage, getCustomerCity };
