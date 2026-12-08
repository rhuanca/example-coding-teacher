# Step 1: ask the age
age = int(input("Age: "))

# Step 2: ask the day
day = input("Day: ")

# Step 3: if the day is Saturday or Sunday, print the weekend price
if day == "Saturday" or day == "Sunday":
    if age < 12:
        print("Child ticket: 7 euros")
    else:
        print("Adult ticket: 12 euros")

# Step 4: elif the day is Wednesday, print the Wednesday price
elif day == "Wednesday":
    if age < 12:
        print("Child ticket: 4 euros")
    else:
        print("Adult ticket: 9 euros")

# Step 5: else, for all other days, move your old code here with 4 more spaces
else:
    # Your old code:
    if age < 12:
        print("Child ticket: 5 euros")
    else:
        print("Adult ticket: 10 euros")
