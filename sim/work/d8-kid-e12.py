# Step 1: ask the age
age = int(input("Age: "))

# Step 2: ask the day
day = input("Day: ")

# Step 3: ask if the person is a member
member = input("Member? ")

# Step 4: find the price for the day and the age
if day == "Saturday" or day == "Sunday":
    if age < 12:
        price = 7
    else:
        price = 12
elif day == "Wednesday":
    if age < 12:
        price = 4
    else:
        price = 9
else:
    if age < 12:
        price = 5
    else:
        price = 10

# Step 5: if member is yes or age is 65 or more, take 2 euros off the price
if member == "yes" or age >= 65:
    price = price - 2


# Step 6: if the age is less than 12, ask about a seat at the front
if age < 12:
    front = input("Front seat? ")
    if front == "yes":
        price = price + 1

# Step 7: print the price with an f-string
print(f"Ticket: {price} euros")
