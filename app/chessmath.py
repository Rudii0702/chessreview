"""Material and static-exchange helpers shared by the analyser and the coach."""
import chess

PIECE_VALUE = {
    chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3,
    chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0,
}
PIECE_NAME = {
    chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop",
    chess.ROOK: "rook", chess.QUEEN: "queen", chess.KING: "king",
}
PIECE_PLURAL = {
    chess.PAWN: "pawns", chess.KNIGHT: "knights", chess.BISHOP: "bishops",
    chess.ROOK: "rooks", chess.QUEEN: "queens", chess.KING: "kings",
}


def material_from(board, color):
    total = 0
    for sq in chess.SQUARES:
        piece = board.piece_at(sq)
        if piece is not None:
            value = PIECE_VALUE[piece.piece_type]
            total += value if piece.color == color else -value
    return total


def material(board):
    """White-relative material balance in pawns."""
    return material_from(board, chess.WHITE)


def exchange_value(board, square, depth=5):
    """Best net material the side to move wins by capturing on `square`."""
    if depth <= 0:
        return 0
    best = 0
    for move in board.legal_moves:
        if move.to_square != square:
            continue
        if board.is_en_passant(move):
            gain = 1
        else:
            victim = board.piece_at(square)
            gain = PIECE_VALUE[victim.piece_type] if victim else 0
        board.push(move)
        try:
            reply = exchange_value(board, square, depth - 1)
        finally:
            board.pop()
        net = gain - reply
        if net > best:
            best = net
    return best


def capture_gain(board, move):
    """(material captured, material recaptured) for a move, best play on that square."""
    if board.is_en_passant(move):
        captured = 1
    else:
        victim = board.piece_at(move.to_square)
        captured = PIECE_VALUE[victim.piece_type] if victim else 0
    board.push(move)
    try:
        if board.is_game_over():
            return captured, 0
        recaptured = exchange_value(board, move.to_square, 5)
    finally:
        board.pop()
    return captured, recaptured


def sacrifice_amount(board, move):
    """Net material the mover gives up with this move (0 = not a sacrifice)."""
    captured, recaptured = capture_gain(board, move)
    return max(0, recaptured - captured)
