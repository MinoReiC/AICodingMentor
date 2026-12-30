// Case 11 (JSX / javascriptreact): Kiểm tra alias languageId "javascriptreact" -> "javascript"
// Mở file này trong VS Code (góc dưới phải hiện JavaScript JSX) và hỏi lỗi vòng lặp/null.

export function OrderSummary({ orders }) {
  // Bug: không kiểm tra orders null/undefined và đọc thuộc tính trực tiếp
  const total = orders.reduce((sum, order) => sum + order.amount, 0);
  return `Total orders: ${orders.length}, amount: ${total}`;
}
