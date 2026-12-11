CREATE DATABASE RakipAnalizDb;
GO

USE RakipAnalizDb;
GO

CREATE TABLE Products (
    product_id INT IDENTITY(1,1) PRIMARY KEY,
    platform NVARCHAR(50) NOT NULL,
    product_name NVARCHAR(255) NOT NULL,
    seller_name NVARCHAR(255) NULL,
    product_url NVARCHAR(500) NOT NULL UNIQUE,
    is_my_product BIT DEFAULT 0,
    created_at DATETIME DEFAULT GETDATE()
);

CREATE TABLE PriceHistory (
    history_id INT IDENTITY(1,1) PRIMARY KEY,
    product_id INT NOT NULL,
    price DECIMAL(10, 2) NOT NULL,
    in_stock BIT DEFAULT 1,
    scraped_at DATETIME DEFAULT GETDATE(),
    FOREIGN KEY (product_id) REFERENCES Products(product_id)
);

CREATE TABLE Reviews (
    review_id INT IDENTITY(1,1) PRIMARY KEY,
    product_id INT NOT NULL,
    external_review_id NVARCHAR(100) NULL,
    rating INT NOT NULL,
    sentiment NVARCHAR(50) NULL,
    complaint_category NVARCHAR(100) NULL,
    review_text NVARCHAR(MAX) NOT NULL,
    scraped_at DATETIME DEFAULT GETDATE(),
    FOREIGN KEY (product_id) REFERENCES Products(product_id)
);

CREATE TABLE Questions (
    question_id INT IDENTITY(1,1) PRIMARY KEY,
    product_id INT NOT NULL,
    external_question_id NVARCHAR(100) NULL,
    question_text NVARCHAR(MAX) NOT NULL,
    answer_text NVARCHAR(MAX) NULL,
    scraped_at DATETIME DEFAULT GETDATE(),
    FOREIGN KEY (product_id) REFERENCES Products(product_id)
);