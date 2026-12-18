fetch("data/products.json")
  .then((response) => response.json())
  .then((products) => {
    const list = document.getElementById("products");
    for (const product of products) {
      const item = document.createElement("li");
      item.textContent = `${product.name}: ${product.description}`;
      list.appendChild(item);
    }
  });
