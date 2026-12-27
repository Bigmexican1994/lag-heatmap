import random
random.seed(1)
orders = [random.randrange(20000) for _ in range(6000)]
seen = []
for o in orders:
    if o not in seen:          # walks the whole list every time
        seen.append(o)
print(len(seen), "different orders")
